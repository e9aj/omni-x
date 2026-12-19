//! Best-effort desktop-process I/O counters around the hidden WebView builder.
//! Windows counts include non-disk I/O and all desktop threads. They exclude
//! WebView/backend child processes and cannot attribute latency to antivirus.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct IoSample {
    read_ops: u64,
    write_ops: u64,
    other_ops: u64,
    read_bytes: u64,
    write_bytes: u64,
    other_bytes: u64,
}

#[cfg(windows)]
pub(crate) fn sample() -> Option<IoSample> {
    use windows_sys::Win32::System::Threading::{
        GetCurrentProcess, GetProcessIoCounters, IO_COUNTERS,
    };
    let mut counters = IO_COUNTERS::default();
    if unsafe { GetProcessIoCounters(GetCurrentProcess(), &mut counters) } == 0 {
        return None;
    }
    Some(IoSample {
        read_ops: counters.ReadOperationCount,
        write_ops: counters.WriteOperationCount,
        other_ops: counters.OtherOperationCount,
        read_bytes: counters.ReadTransferCount,
        write_bytes: counters.WriteTransferCount,
        other_bytes: counters.OtherTransferCount,
    })
}

impl IoSample {
    /// Counter regressions make the observation unavailable rather than zero.
    pub(crate) fn delta(self, start: Self) -> Option<Self> {
        Some(Self {
            read_ops: self.read_ops.checked_sub(start.read_ops)?,
            write_ops: self.write_ops.checked_sub(start.write_ops)?,
            other_ops: self.other_ops.checked_sub(start.other_ops)?,
            read_bytes: self.read_bytes.checked_sub(start.read_bytes)?,
            write_bytes: self.write_bytes.checked_sub(start.write_bytes)?,
            other_bytes: self.other_bytes.checked_sub(start.other_bytes)?,
        })
    }

    pub(crate) fn marker(self) -> String {
        format!(
            "desktop_io_read_ops={} desktop_io_write_ops={} desktop_io_other_ops={} desktop_io_read_bytes={} desktop_io_write_bytes={} desktop_io_other_bytes={}",
            self.read_ops, self.write_ops, self.other_ops,
            self.read_bytes, self.write_bytes, self.other_bytes
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn delta_requires_all_counters_to_be_monotonic() {
        let start = IoSample {
            read_ops: 5,
            write_ops: 4,
            other_ops: 3,
            read_bytes: 100,
            write_bytes: 200,
            other_bytes: 300,
        };
        let end = IoSample {
            read_ops: 7,
            write_ops: 5,
            other_ops: 3,
            read_bytes: 150,
            write_bytes: 240,
            other_bytes: 310,
        };
        assert_eq!(end.delta(start).unwrap().marker(),
            "desktop_io_read_ops=2 desktop_io_write_ops=1 desktop_io_other_ops=0 desktop_io_read_bytes=50 desktop_io_write_bytes=40 desktop_io_other_bytes=10");
        assert!(start.delta(end).is_none());
        assert!(IoSample {
            other_bytes: 299,
            ..end
        }
        .delta(start)
        .is_none());
    }

    #[cfg(windows)]
    #[test]
    fn current_process_counters_are_available_and_monotonic() {
        let start = sample().expect("desktop process I/O counters");
        let end = sample().expect("desktop process I/O counters");
        assert!(end.delta(start).is_some());
    }
}
