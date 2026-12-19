use std::{
    fs::{File, OpenOptions},
    io::{self, Write},
    path::PathBuf,
    sync::{Mutex, OnceLock},
};

/// Keep the append handle open between supervisor messages. Each record is
/// written immediately, so startup and shutdown observers can still read it.
struct AppendLog {
    path: PathBuf,
    file: Mutex<Option<File>>,
}

impl AppendLog {
    fn new(path: PathBuf) -> Self {
        Self {
            path,
            file: Mutex::new(None),
        }
    }

    fn append(&self, record: &[u8]) -> io::Result<()> {
        let mut file = self
            .file
            .lock()
            .map_err(|_| io::Error::other("log lock poisoned"))?;
        if file.is_none() {
            *file = Some(
                OpenOptions::new()
                    .create(true)
                    .append(true)
                    .open(&self.path)?,
            );
        }
        let result = file
            .as_mut()
            .expect("append handle opened")
            .write_all(record);
        if result.is_err() {
            // Retry opening on the next message if the handle became unusable.
            *file = None;
        }
        result
    }
}

pub(crate) fn supervisor_log(message: &str) {
    static LOG: OnceLock<AppendLog> = OnceLock::new();
    let log = LOG
        .get_or_init(|| AppendLog::new(std::env::temp_dir().join("omnix-desktop-supervisor.log")));
    let record = format!("pid={} {message}\n", std::process::id());
    let _ = log.append(record.as_bytes());
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        fs,
        sync::Arc,
        thread,
        time::{Instant, SystemTime, UNIX_EPOCH},
    };

    fn test_directory() -> PathBuf {
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "omnix-startup-log-test-{}-{stamp}",
            std::process::id()
        ));
        fs::create_dir(&path).unwrap();
        path
    }

    #[test]
    fn records_are_immediately_visible_and_writers_do_not_interleave() {
        let dir = test_directory();
        let path = dir.join("supervisor.log");
        let log = Arc::new(AppendLog::new(path.clone()));
        let writers: Vec<_> = (0..4)
            .map(|writer| {
                let log = Arc::clone(&log);
                thread::spawn(move || {
                    for item in 0..100 {
                        log.append(format!("{writer}:{item}\n").as_bytes()).unwrap();
                    }
                })
            })
            .collect();
        for writer in writers {
            writer.join().unwrap();
        }
        let contents = fs::read_to_string(&path).unwrap();
        assert_eq!(contents.lines().count(), 400);
        for writer in 0..4 {
            for item in 0..100 {
                assert!(contents
                    .lines()
                    .any(|line| line == format!("{writer}:{item}")));
            }
        }
        drop(log);
        fs::remove_file(path).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn retries_after_open_failure() {
        let dir = test_directory();
        let parent = dir.join("later");
        let path = parent.join("supervisor.log");
        let log = AppendLog::new(path.clone());
        assert!(log.append(b"first\n").is_err());
        fs::create_dir(&parent).unwrap();
        log.append(b"second\n").unwrap();
        assert_eq!(fs::read(&path).unwrap(), b"second\n");
        drop(log);
        fs::remove_file(path).unwrap();
        fs::remove_dir(parent).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    /// Local filesystem microbenchmark only. It does not measure WebView startup.
    #[test]
    #[ignore]
    fn benchmark_append_handle_reuse() {
        let dir = test_directory();
        let old_path = dir.join("reopen.log");
        let new_path = dir.join("reuse.log");
        let record = b"pid=1234 startup diagnostic marker\n";
        let mut reopen_times = Vec::new();
        let mut reuse_times = Vec::new();
        for round in 0..7 {
            let measure_reopen = || {
                let start = Instant::now();
                for _ in 0..1000 {
                    OpenOptions::new()
                        .create(true)
                        .append(true)
                        .open(&old_path)
                        .unwrap()
                        .write_all(record)
                        .unwrap();
                }
                start.elapsed().as_micros()
            };
            let measure_reuse = || {
                let log = AppendLog::new(new_path.clone());
                let start = Instant::now();
                for _ in 0..1000 {
                    log.append(record).unwrap();
                }
                start.elapsed().as_micros()
            };
            if round % 2 == 0 {
                reopen_times.push(measure_reopen());
                reuse_times.push(measure_reuse());
            } else {
                reuse_times.push(measure_reuse());
                reopen_times.push(measure_reopen());
            }
        }
        assert_eq!(fs::read(&old_path).unwrap(), fs::read(&new_path).unwrap());
        reopen_times.sort_unstable();
        reuse_times.sort_unstable();
        println!(
            "1000 records, median of 7: reopen={} us, reuse={} us",
            reopen_times[3], reuse_times[3]
        );
        fs::remove_file(old_path).unwrap();
        fs::remove_file(new_path).unwrap();
        fs::remove_dir(dir).unwrap();
    }
}
