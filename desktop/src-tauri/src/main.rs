// Keep both debug and packaged Windows launches windowed.  Startup and
// supervisor diagnostics are written through `startup_log`; a console window
// must never flash over the desktop UI.
#![cfg_attr(windows, windows_subsystem = "windows")]

mod screen_png_export;
mod local_file_export;
mod studio_markdown_export;
mod workspace_profile_export;
mod unsent_draft_export;
mod migration_markdown_export;
mod skill_markdown_export;
mod guardian_markdown_export;
mod migration_source_picker;
mod meeting_json_export;
mod update_rollback_export;
mod reviewed_json_export;
#[cfg(windows)]
mod startup_io;
#[cfg(windows)]
mod orphan_identity;
mod startup_log;

use serde::Serialize;
use serde_json::{json, Value};
use std::{
    io::{Read, Write},
    net::{TcpStream, ToSocketAddrs},
    process::{Child, Command},
    sync::{
        atomic::{AtomicBool, AtomicU32, Ordering},
        Mutex, OnceLock,
    },
    thread,
    time::{Duration, Instant},
};
use tauri::{AppHandle, Emitter, Manager, State, WindowEvent};

const PORT: u16 = 27451;

fn supervisor_log(message: &str) {
    startup_log::supervisor_log(message);
}

#[cfg(windows)]
const WM_CLOSE_MESSAGE: u32 = 0x0010;
#[cfg(windows)]
const WM_NCDESTROY_MESSAGE: u32 = 0x0082;
#[cfg(windows)]
const WINDOW_CLOSE_SUBCLASS_ID: usize = 0x4F4D_4E49; // "OMNI"

#[cfg(windows)]
struct WindowSubclassInstallContext {
    app: AppHandle,
    primary_hwnd: isize,
    process_id: u32,
    thread_id: u32,
    installed: usize,
}

/// Installs the shutdown hook on any additional top-level OMNI-X windows that
/// belong to this UI thread. The early Windows close path may target a native
/// top-level HWND different from the WebviewWindow handle returned at build.
#[cfg(windows)]
unsafe extern "system" fn install_thread_window_subclass(
    hwnd: windows_sys::Win32::Foundation::HWND,
    data: isize,
) -> i32 {
    use windows_sys::Win32::UI::Shell::{GetWindowSubclass, SetWindowSubclass};

    let context = &mut *(data as *mut WindowSubclassInstallContext);
    if hwnd as isize == context.primary_hwnd {
        return 1;
    }
    let mut owner_process = 0;
    let owner_thread = windows_sys::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId(
        hwnd,
        &mut owner_process,
    );
    if owner_process != context.process_id {
        return 1;
    }
    supervisor_log(&format!(
        "same-process top-level window hwnd=0x{:X} owner_thread_id={} ui_thread_id={}",
        hwnd as usize, owner_thread, context.thread_id
    ));
    if owner_thread != context.thread_id {
        return 1;
    }
    let mut existing_ref_data = 0usize;
    if GetWindowSubclass(
        hwnd,
        Some(native_window_subclass_proc),
        WINDOW_CLOSE_SUBCLASS_ID,
        &mut existing_ref_data,
    ) != 0
    {
        return 1;
    }
    let app_reference = Box::into_raw(Box::new(context.app.clone()));
    if SetWindowSubclass(
        hwnd,
        Some(native_window_subclass_proc),
        WINDOW_CLOSE_SUBCLASS_ID,
        app_reference as usize,
    ) != 0
    {
        context.installed += 1;
        supervisor_log(&format!(
            "native Windows close handler installed on related UI-thread window hwnd=0x{:X}",
            hwnd as usize
        ));
    } else {
        drop(Box::from_raw(app_reference));
    }
    1
}

#[cfg(windows)]
fn install_related_ui_thread_window_subclasses(app: &AppHandle, primary_hwnd: isize) -> usize {
    use windows_sys::Win32::{
        System::Threading::{GetCurrentProcessId, GetCurrentThreadId},
        UI::WindowsAndMessaging::EnumWindows,
    };

    let mut context = WindowSubclassInstallContext {
        app: app.clone(),
        primary_hwnd,
        process_id: unsafe { GetCurrentProcessId() },
        thread_id: unsafe { GetCurrentThreadId() },
        installed: 0,
    };
    unsafe {
        EnumWindows(
            Some(install_thread_window_subclass),
            &mut context as *mut _ as isize,
        );
    }
    context.installed
}

/// Handles a Windows close message before WebView2's WndProc can hide the
/// window without notifying Tauri during its early native startup path.
#[cfg(windows)]
unsafe extern "system" fn native_window_subclass_proc(
    hwnd: windows_sys::Win32::Foundation::HWND,
    message: u32,
    wparam: windows_sys::Win32::Foundation::WPARAM,
    lparam: windows_sys::Win32::Foundation::LPARAM,
    subclass_id: usize,
    ref_data: usize,
) -> windows_sys::Win32::Foundation::LRESULT {
    use windows_sys::Win32::UI::Shell::{DefSubclassProc, RemoveWindowSubclass};

    if message == WM_CLOSE_MESSAGE && ref_data != 0 {
        let app = &*(ref_data as *const AppHandle);
        if should_prevent_native_close(app.state::<BackendState>().exiting.load(Ordering::SeqCst)) {
            supervisor_log(&format!(
                "native WM_CLOSE intercepted by OMNI-X shutdown handler hwnd=0x{:X}",
                hwnd as usize
            ));
            begin_backend_shutdown(app.clone());
            return 0;
        }
    }

    if message == WM_NCDESTROY_MESSAGE {
        let _ = RemoveWindowSubclass(hwnd, Some(native_window_subclass_proc), subclass_id);
        if ref_data != 0 {
            drop(Box::from_raw(ref_data as *mut AppHandle));
        }
    }

    DefSubclassProc(hwnd, message, wparam, lparam)
}

struct BackendState {
    child: Mutex<Option<Child>>,
    token: String,
    stopping: AtomicBool,
    exiting: AtomicBool,
    starting: AtomicBool,
    restart_attempts: AtomicU32,
    launched_at: Instant,
}

struct StartupGuard<'a>(&'a AtomicBool);

impl Drop for StartupGuard<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

fn should_restart(
    child_present: bool,
    child_exited: bool,
    wait_failed: bool,
    stopping: bool,
) -> bool {
    !stopping && (!child_present || (child_exited && !wait_failed))
}

fn retry_initial_backend_start(
    mut start: impl FnMut(u32) -> bool,
    mut pause: impl FnMut(Duration),
) -> bool {
    for attempt in 1..=3 {
        if start(attempt) {
            return true;
        }
        pause(Duration::from_millis(500));
    }
    false
}

#[derive(Serialize)]
struct BackendStatus {
    connected: bool,
    endpoint: String,
    version: Option<String>,
    error: Option<String>,
}

#[derive(Serialize, Clone)]
struct LocalResourceMetrics {
    cpu_percent: Option<f64>,
    memory_bytes: u64,
    process_count: u32,
    sampled_at_ms: u128,
    gpu_percent: Option<f64>,
}

#[cfg(windows)]
struct ResourceBaseline {
    sampled_at: Instant,
    processes: std::collections::HashMap<u32, (u64, u64)>,
}

#[cfg(windows)]
static RESOURCE_BASELINE: OnceLock<Mutex<Option<ResourceBaseline>>> = OnceLock::new();

#[tauri::command]
fn local_resource_metrics() -> LocalResourceMetrics {
    #[cfg(windows)]
    {
        windows_process_tree_metrics()
    }
    #[cfg(not(windows))]
    {
        LocalResourceMetrics {
            cpu_percent: None,
            memory_bytes: 0,
            process_count: 0,
            sampled_at_ms: 0,
            gpu_percent: None,
        }
    }
}

#[cfg(windows)]
fn windows_process_tree_metrics() -> LocalResourceMetrics {
    use std::{collections::HashMap, mem::size_of};
    use windows_sys::Win32::{
        Foundation::{CloseHandle, INVALID_HANDLE_VALUE},
        System::{
            Diagnostics::ToolHelp::{
                CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W,
                TH32CS_SNAPPROCESS,
            },
            ProcessStatus::{GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS},
            Threading::{
                GetCurrentProcessId, GetProcessTimes, OpenProcess,
                PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_VM_READ,
            },
        },
    };

    let mut memory_bytes = 0u64;
    let mut process_count = 0u32;
    let mut samples = HashMap::new();
    let mut process_ids = std::collections::HashSet::new();
    let snapshot = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
    if snapshot != INVALID_HANDLE_VALUE {
        let mut parents = HashMap::new();
        let mut entry: PROCESSENTRY32W = unsafe { std::mem::zeroed() };
        entry.dwSize = size_of::<PROCESSENTRY32W>() as u32;
        unsafe {
            if Process32FirstW(snapshot, &mut entry) != 0 {
                loop {
                    parents.insert(entry.th32ProcessID, entry.th32ParentProcessID);
                    if Process32NextW(snapshot, &mut entry) == 0 {
                        break;
                    }
                }
            }
            CloseHandle(snapshot);
        }

        let root = unsafe { GetCurrentProcessId() };
        let tree_pids: Vec<u32> = parents
            .keys()
            .copied()
            .filter(|pid| {
                if *pid == root {
                    return true;
                }
                let mut current = *pid;
                for _ in 0..32 {
                    let Some(parent) = parents.get(&current).copied() else {
                        return false;
                    };
                    if parent == root {
                        return true;
                    }
                    if parent == 0 || parent == current {
                        return false;
                    }
                    current = parent;
                }
                false
            })
            .collect();

        for pid in tree_pids {
            process_ids.insert(pid);
            let handle =
                unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, 0, pid) };
            if handle.is_null() {
                continue;
            }
            let mut creation = Default::default();
            let mut exit = Default::default();
            let mut kernel = Default::default();
            let mut user = Default::default();
            let times_ok = unsafe {
                GetProcessTimes(handle, &mut creation, &mut exit, &mut kernel, &mut user)
            } != 0;
            let mut counters = PROCESS_MEMORY_COUNTERS {
                cb: size_of::<PROCESS_MEMORY_COUNTERS>() as u32,
                ..Default::default()
            };
            let memory_ok =
                unsafe { GetProcessMemoryInfo(handle, &mut counters, counters.cb) } != 0;
            unsafe {
                CloseHandle(handle);
            }
            if times_ok {
                let creation_ticks =
                    filetime_ticks(creation.dwHighDateTime, creation.dwLowDateTime);
                let cpu_ticks = filetime_ticks(kernel.dwHighDateTime, kernel.dwLowDateTime)
                    .saturating_add(filetime_ticks(user.dwHighDateTime, user.dwLowDateTime));
                samples.insert(pid, (creation_ticks, cpu_ticks));
            }
            if memory_ok {
                memory_bytes = memory_bytes.saturating_add(counters.WorkingSetSize as u64);
                process_count = process_count.saturating_add(1);
            }
        }
    }

    let now = Instant::now();
    let baseline = RESOURCE_BASELINE.get_or_init(|| Mutex::new(None));
    let cpu_percent = baseline
        .lock()
        .ok()
        .and_then(|mut previous| {
            let elapsed = previous
                .as_ref()
                .map(|sample| sample.sampled_at.elapsed().as_secs_f64());
            let mut delta = 0u64;
            if let Some(previous) = previous.as_ref() {
                for (pid, (creation, cpu)) in &samples {
                    if let Some((old_creation, old_cpu)) = previous.processes.get(pid) {
                        if creation == old_creation {
                            delta = delta.saturating_add(cpu.saturating_sub(*old_cpu));
                        }
                    }
                }
            }
            let result = elapsed.and_then(|seconds| {
                let cores = std::thread::available_parallelism()
                    .map(usize::from)
                    .unwrap_or(1);
                cpu_usage_percent(delta, seconds, cores)
            });
            *previous = Some(ResourceBaseline {
                sampled_at: now,
                processes: samples,
            });
            result
        });

    LocalResourceMetrics {
        cpu_percent,
        memory_bytes,
        process_count,
        sampled_at_ms: std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|duration| duration.as_millis())
            .unwrap_or_default(),
        gpu_percent: windows_process_tree_gpu_percent(&process_ids),
    }
}

#[cfg(windows)]
fn windows_process_tree_gpu_percent(process_ids: &std::collections::HashSet<u32>) -> Option<f64> {
    use windows_sys::Win32::System::Performance::{
        PdhAddEnglishCounterW, PdhCloseQuery, PdhCollectQueryData, PdhGetFormattedCounterArrayW,
        PdhOpenQueryW, PDH_FMT_COUNTERVALUE_ITEM_W, PDH_FMT_DOUBLE, PDH_HCOUNTER, PDH_HQUERY,
        PDH_MORE_DATA,
    };

    // Keep one PDH query alive so the rate counter can compare successive samples.
    // Store handles as integers because Windows handle pointers are not Send; all use is
    // serialized by the mutex and the query contains no user-provided paths or data.
    static GPU_COUNTER: OnceLock<Mutex<Option<(usize, usize)>>> = OnceLock::new();
    let slot = GPU_COUNTER.get_or_init(|| Mutex::new(None));
    let mut guard = slot.lock().ok()?;
    if guard.is_none() {
        let mut query: PDH_HQUERY = std::ptr::null_mut();
        if unsafe { PdhOpenQueryW(std::ptr::null(), 0, &mut query) } != 0 {
            return None;
        }
        let path: Vec<u16> = "\\GPU Engine(*)\\Utilization Percentage\0"
            .encode_utf16()
            .collect();
        let mut counter: PDH_HCOUNTER = std::ptr::null_mut();
        let added = unsafe { PdhAddEnglishCounterW(query, path.as_ptr(), 0, &mut counter) };
        if added != 0 {
            unsafe { PdhCloseQuery(query) };
            return None;
        }
        *guard = Some((query as usize, counter as usize));
    }
    let (query, counter) = guard.as_ref().copied()?;
    let query = query as PDH_HQUERY;
    let counter = counter as PDH_HCOUNTER;
    if unsafe { PdhCollectQueryData(query) } != 0 {
        return None;
    }

    let mut byte_count = 0u32;
    let mut item_count = 0u32;
    let sizing = unsafe {
        PdhGetFormattedCounterArrayW(
            counter,
            PDH_FMT_DOUBLE,
            &mut byte_count,
            &mut item_count,
            std::ptr::null_mut(),
        )
    };
    if sizing != PDH_MORE_DATA || byte_count == 0 || byte_count > 1024 * 1024 {
        return None;
    }
    let capacity = (byte_count as usize)
        .checked_add(std::mem::size_of::<PDH_FMT_COUNTERVALUE_ITEM_W>() - 1)?
        / std::mem::size_of::<PDH_FMT_COUNTERVALUE_ITEM_W>();
    let mut items = vec![PDH_FMT_COUNTERVALUE_ITEM_W::default(); capacity];
    let mut actual_bytes = byte_count;
    let status = unsafe {
        PdhGetFormattedCounterArrayW(
            counter,
            PDH_FMT_DOUBLE,
            &mut actual_bytes,
            &mut item_count,
            items.as_mut_ptr(),
        )
    };
    if status != 0 || item_count as usize > items.len() {
        return None;
    }
    let mut values = Vec::with_capacity(item_count as usize);
    for item in items.iter().take(item_count as usize) {
        if item.FmtValue.CStatus != 0 || item.szName.is_null() {
            continue;
        }
        let mut len = 0usize;
        while len < 512 && unsafe { *item.szName.add(len) } != 0 {
            len += 1;
        }
        if len == 512 {
            continue;
        }
        let name =
            String::from_utf16_lossy(unsafe { std::slice::from_raw_parts(item.szName, len) });
        let value = unsafe { item.FmtValue.Anonymous.doubleValue };
        values.push((name, value));
    }
    gpu_engine_usage_percent(
        values.iter().map(|(name, value)| (name.as_str(), *value)),
        process_ids,
    )
}

fn gpu_engine_usage_percent<'a>(
    engines: impl IntoIterator<Item = (&'a str, f64)>,
    process_ids: &std::collections::HashSet<u32>,
) -> Option<f64> {
    let mut total = 0.0f64;
    let mut matched = false;
    let pid_fragments: Vec<String> = process_ids
        .iter()
        .map(|pid| format!("pid_{pid}_"))
        .collect();
    for (name, value) in engines {
        let belongs_to_tree = pid_fragments.iter().any(|fragment| name.contains(fragment));
        if belongs_to_tree && name.contains("_engtype_3D") && value.is_finite() && value >= 0.0 {
            total += value;
            matched = true;
        }
    }
    matched.then_some(total.clamp(0.0, 100.0))
}

#[cfg(windows)]
fn filetime_ticks(high: u32, low: u32) -> u64 {
    (u64::from(high) << 32) | u64::from(low)
}

#[cfg(windows)]
#[derive(Clone, Copy)]
struct WindowBuildCpuSample {
    thread_ticks: u64,
    process_ticks: u64,
    system_idle_ticks: u64,
    system_kernel_ticks: u64,
    system_user_ticks: u64,
}

#[cfg(windows)]
fn window_build_cpu_sample() -> Option<WindowBuildCpuSample> {
    use windows_sys::Win32::System::Threading::{
        GetCurrentProcess, GetCurrentThread, GetProcessTimes, GetSystemTimes, GetThreadTimes,
    };

    let mut created = Default::default();
    let mut exited = Default::default();
    let mut kernel = Default::default();
    let mut user = Default::default();
    if unsafe {
        GetThreadTimes(
            GetCurrentThread(),
            &mut created,
            &mut exited,
            &mut kernel,
            &mut user,
        )
    } == 0
    {
        return None;
    }
    let thread_ticks = filetime_ticks(kernel.dwHighDateTime, kernel.dwLowDateTime)
        .saturating_add(filetime_ticks(user.dwHighDateTime, user.dwLowDateTime));
    if unsafe {
        GetProcessTimes(
            GetCurrentProcess(),
            &mut created,
            &mut exited,
            &mut kernel,
            &mut user,
        )
    } == 0
    {
        return None;
    }
    let process_ticks = filetime_ticks(kernel.dwHighDateTime, kernel.dwLowDateTime)
        .saturating_add(filetime_ticks(user.dwHighDateTime, user.dwLowDateTime));
    let mut idle = Default::default();
    if unsafe { GetSystemTimes(&mut idle, &mut kernel, &mut user) } == 0 {
        return None;
    }
    Some(WindowBuildCpuSample {
        thread_ticks,
        process_ticks,
        system_idle_ticks: filetime_ticks(idle.dwHighDateTime, idle.dwLowDateTime),
        system_kernel_ticks: filetime_ticks(kernel.dwHighDateTime, kernel.dwLowDateTime),
        system_user_ticks: filetime_ticks(user.dwHighDateTime, user.dwLowDateTime),
    })
}

#[cfg(windows)]
fn window_build_cpu_delta(
    start: &WindowBuildCpuSample,
    end: &WindowBuildCpuSample,
) -> Option<(u64, u64, u32)> {
    let system_kernel = end.system_kernel_ticks.checked_sub(start.system_kernel_ticks)?;
    let system_user = end.system_user_ticks.checked_sub(start.system_user_ticks)?;
    let system_idle = end.system_idle_ticks.checked_sub(start.system_idle_ticks)?;
    let system_total = system_kernel.checked_add(system_user)?;
    if system_total == 0 || system_idle > system_total {
        return None;
    }
    let system_busy_percent = ((u128::from(system_total - system_idle) * 100
        + u128::from(system_total / 2))
        / u128::from(system_total)) as u32;
    Some((
        end.thread_ticks.checked_sub(start.thread_ticks)? / 10_000,
        end.process_ticks.checked_sub(start.process_ticks)? / 10_000,
        system_busy_percent,
    ))
}

fn cpu_usage_percent(delta_ticks: u64, elapsed_seconds: f64, logical_cores: usize) -> Option<f64> {
    if !elapsed_seconds.is_finite() || elapsed_seconds <= 0.0 || logical_cores == 0 {
        return None;
    }
    Some(
        ((delta_ticks as f64 / 10_000_000.0 / elapsed_seconds / logical_cores as f64) * 100.0)
            .clamp(0.0, 100.0),
    )
}

fn token() -> String {
    if let Ok(value) = std::env::var("OMNIX_IPC_TOKEN") {
        if !value.trim().is_empty() {
            return value;
        }
    }
    random_token().expect("operating-system randomness is unavailable")
}

fn random_token() -> Result<String, getrandom::Error> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes)?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn read_bounded_response(reader: impl Read, limit: u64) -> Result<String, String> {
    let mut bytes = Vec::new();
    reader
        .take(limit + 1)
        .read_to_end(&mut bytes)
        .map_err(|error| error.to_string())?;
    if bytes.len() as u64 > limit {
        return Err("backend response exceeds the desktop size limit".into());
    }
    String::from_utf8(bytes).map_err(|_| "backend response is not valid UTF-8".into())
}

fn read_bounded_stream_until(
    stream: &mut TcpStream,
    limit: u64,
    deadline: Instant,
) -> Result<String, String> {
    let mut bytes = Vec::new();
    let mut buffer = [0u8; 8192];
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err("backend readiness probe timed out".into());
        }
        stream
            .set_read_timeout(Some(remaining.max(Duration::from_millis(1))))
            .map_err(|error| error.to_string())?;
        match stream.read(&mut buffer) {
            Ok(0) => break,
            Ok(count) => {
                if bytes.len().saturating_add(count) as u64 > limit {
                    return Err("backend response exceeds the desktop size limit".into());
                }
                bytes.extend_from_slice(&buffer[..count]);
            }
            Err(error) if error.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(error.to_string()),
        }
    }
    String::from_utf8(bytes).map_err(|_| "backend response is not valid UTF-8".into())
}

fn request_on_stream(
    mut stream: TcpStream,
    state: &BackendState,
    method: &str,
    path: &str,
    payload: Option<Value>,
    read_timeout: Duration,
    total_deadline: bool,
) -> Result<Value, String> {
    // Shutdown must reach owned-process cleanup even if the peer trickles a
    // response indefinitely. Include the request write in the same deadline.
    let total_deadline = total_deadline || path == "/v1/shutdown";
    let deadline = Instant::now() + read_timeout;
    stream
        .set_read_timeout(Some(read_timeout))
        .map_err(|e| e.to_string())?;
    let body = payload.map(|value| value.to_string()).unwrap_or_default();
    let request = format!("{} {} HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {}\r\nOrigin: tauri://localhost\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}", method, path, state.token, body.len(), body);
    if total_deadline {
        let mut remaining = request.as_bytes();
        while !remaining.is_empty() {
            let time_left = deadline.saturating_duration_since(Instant::now());
            if time_left.is_zero() {
                return Err("backend request timed out".into());
            }
            stream.set_write_timeout(Some(time_left.max(Duration::from_millis(1))))
                .map_err(|error| error.to_string())?;
            match stream.write(remaining) {
                Ok(0) => return Err("backend request could not be written".into()),
                Ok(count) => remaining = &remaining[count..],
                Err(error) if error.kind() == std::io::ErrorKind::Interrupted => continue,
                Err(error) => return Err(error.to_string()),
            }
        }
    } else {
        stream.write_all(request.as_bytes()).map_err(|error| error.to_string())?;
    }
    let response = if total_deadline {
        read_bounded_stream_until(&mut stream, 32_000_000, deadline)?
    } else {
        read_bounded_response(stream, 32_000_000)?
    };
    let status = response.lines().next().unwrap_or("");
    let json_body = response.split("\r\n\r\n").nth(1).unwrap_or("");
    let value: Value = serde_json::from_str(json_body).map_err(|e| e.to_string())?;
    if !is_success_status(status) {
        return Err(backend_error(path, &value));
    }
    Ok(value)
}

fn is_success_status(status_line: &str) -> bool {
    status_line
        .split_ascii_whitespace()
        .nth(1)
        .and_then(|value| value.parse::<u16>().ok())
        .is_some_and(|status| (200..300).contains(&status))
}

fn request(
    state: &BackendState,
    method: &str,
    path: &str,
    payload: Option<Value>,
) -> Result<Value, String> {
    let stream = TcpStream::connect_timeout(
        &("127.0.0.1", PORT)
            .to_socket_addrs()
            .map_err(|e| e.to_string())?
            .next()
            .ok_or("no loopback address")?,
        Duration::from_secs(2),
    )
    .map_err(|e| e.to_string())?;
    let quick_request = matches!(
        path,
        "/v1/health" | "/v1/approvals" | "/v1/stop" | "/v1/shutdown" | "/v1/sessions" | "/v1/learning"
    ) || (method == "GET" && (path == "/v1/tasks" || path == "/v1/schedules"))
        || path.starts_with("/v1/chat/stream?")
        || path.starts_with("/v1/sessions/");
    request_on_stream(
        stream,
        state,
        method,
        path,
        payload,
        Duration::from_secs(if path == "/v1/voice/record" { 375 } else if quick_request { 5 } else { 180 }),
        false,
    )
}

fn startup_health_probe(state: &BackendState) -> Result<Option<Value>, String> {
    let address = ("127.0.0.1", PORT)
        .to_socket_addrs()
        .map_err(|error| error.to_string())?
        .next()
        .ok_or("no loopback address")?;
    startup_health_probe_at(state, address)
}

fn startup_health_probe_at(
    state: &BackendState,
    address: std::net::SocketAddr,
) -> Result<Option<Value>, String> {
    let stream = match TcpStream::connect_timeout(&address, Duration::from_millis(300)) {
        Ok(stream) => stream,
        // Match the old occupancy check: a TCP connection that cannot be
        // established is not evidence of a listening service. The bounded
        // timeout prevents cold start from waiting for the OS connect default.
        Err(error)
            if matches!(
                error.kind(),
                std::io::ErrorKind::ConnectionRefused | std::io::ErrorKind::TimedOut
            ) =>
        {
            return Ok(None)
        }
        Err(error) => return Err(format!("could not safely check the backend port: {error}")),
    };
    request_on_stream(
        stream,
        state,
        "GET",
        "/v1/health",
        None,
        Duration::from_millis(750),
        true,
    )
    .map(Some)
    .map_err(|_| "loopback port is occupied but did not return authenticated backend health".into())
}

fn backend_error(path: &str, value: &Value) -> String {
    let message = value["error"].as_str().unwrap_or("backend request failed");
    if path == "/v1/chat" {
        if let Some(session_id) = value["session_id"].as_str().filter(|id| !id.is_empty()) {
            return json!({"omnix_chat_error": message, "session_id": session_id, "activity": value["activity"]}).to_string();
        }
    }
    message.to_string()
}

fn encode_query(value: &str) -> String {
    value
        .bytes()
        .map(|byte| match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'/' => {
                (byte as char).to_string()
            }
            _ => format!("%{byte:02X}"),
        })
        .collect()
}

fn terminate_authenticated_orphan(pid: u32, created: u64) -> Result<(), String> {
    if pid == std::process::id() {
        return Err("refusing to terminate the desktop process".into());
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let _pinned = orphan_identity::pin_authenticated_process(pid, created)?;
        let status = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .creation_flags(0x0800_0000)
            .status()
            .map_err(|error| format!("failed to terminate owned backend {pid}: {error}"))?;
        if status.success() {
            Ok(())
        } else {
            Err(format!("taskkill failed for owned backend {pid}: {status}"))
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (pid, created);
        Err("orphan backend recovery is only supported on Windows".into())
    }
}

#[cfg(windows)]
fn process_parent_pid(pid: u32) -> Option<u32> {
    use std::mem::{size_of, zeroed};
    use windows_sys::Win32::Foundation::{CloseHandle, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::System::Diagnostics::ToolHelp::{
        CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W,
        TH32CS_SNAPPROCESS,
    };
    unsafe {
        let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if snapshot == INVALID_HANDLE_VALUE {
            return None;
        }
        let mut entry: PROCESSENTRY32W = zeroed();
        entry.dwSize = size_of::<PROCESSENTRY32W>() as u32;
        let mut found = None;
        if Process32FirstW(snapshot, &mut entry) != 0 {
            loop {
                if entry.th32ProcessID == pid {
                    found = Some(entry.th32ParentProcessID);
                    break;
                }
                if Process32NextW(snapshot, &mut entry) == 0 {
                    break;
                }
            }
        }
        CloseHandle(snapshot);
        found
    }
}

fn pid_is_in_ancestry<F>(pid: u32, launcher_pid: u32, mut parent_of: F) -> bool
where
    F: FnMut(u32) -> Option<u32>,
{
    if pid == launcher_pid {
        return true;
    }
    let mut current = pid;
    for _ in 0..32 {
        let Some(parent) = parent_of(current) else {
            return false;
        };
        if parent == launcher_pid {
            return true;
        }
        if parent == 0 || parent == current {
            return false;
        }
        current = parent;
    }
    false
}

#[cfg(windows)]
fn process_is_owned_descendant(pid: u32, launcher_pid: u32) -> bool {
    pid_is_in_ancestry(pid, launcher_pid, process_parent_pid)
}

#[cfg(not(windows))]
fn process_is_owned_descendant(pid: u32, launcher_pid: u32) -> bool {
    pid == launcher_pid
}

fn start_backend(app: &AppHandle, state: &BackendState) -> Result<(), String> {
    if state.stopping.load(Ordering::SeqCst) {
        return Err("backend is stopping".into());
    }
    if state
        .starting
        .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
        .is_err()
    {
        return Err("backend startup already in progress".into());
    }
    let _startup_guard = StartupGuard(&state.starting);
    if state
        .child
        .lock()
        .map_err(|_| "backend lock poisoned".to_string())?
        .as_ref()
        .is_some()
    {
        return Ok(());
    }
    let preflight_started = Instant::now();
    let existing_health = startup_health_probe(state);
    supervisor_log(&format!(
        "startup single health/occupancy probe elapsed_ms={}",
        preflight_started.elapsed().as_millis()
    ));
    if let Some(value) = existing_health? {
        if let (Some(pid), Some(created)) = (
            value["pid"].as_u64().and_then(|value| u32::try_from(value).ok()),
            value["process_created"].as_u64(),
        ) {
            supervisor_log(&format!(
                "authenticated orphan detected pid={pid}; terminating exact PID"
            ));
            terminate_authenticated_orphan(pid, created)?;
            for _ in 0..20 {
                if request(state, "GET", "/v1/health", None).is_err() {
                    break;
                }
                thread::sleep(Duration::from_millis(100));
            }
        } else {
            return Err("authenticated backend is reachable without a verifiable process identity".into());
        }
    }
    let resource_dir = app
        .path()
        .resource_dir()
        .map_err(|e| format!("backend resource path unavailable: {e}"))?;
    let bundled = [
        resource_dir.join("omnix-backend.exe"),
        resource_dir.join("omnix-backend-x86_64-pc-windows-msvc.exe"),
        resource_dir.join("binaries").join("omnix-backend.exe"),
        resource_dir
            .join("binaries")
            .join("omnix-backend-x86_64-pc-windows-msvc.exe"),
    ]
    .into_iter()
    .find(|path| path.is_file());
    eprintln!(
        "OMNI-X backend sidecar discovery: {}",
        bundled
            .as_ref()
            .map(|path| path.display().to_string())
            .unwrap_or_else(|| "not found".into())
    );
    let mut command;
    if let Some(bundled) = bundled.as_ref() {
        command = Command::new(bundled);
        command.args(["--port", &PORT.to_string()]);
        command.current_dir(&resource_dir);
    } else {
        if !cfg!(debug_assertions) && std::env::var_os("OMNIX_PYTHON").is_none() {
            return Err(format!(
                "managed backend sidecar not found under {}",
                resource_dir.display()
            ));
        }
        let python = std::env::var("OMNIX_PYTHON").unwrap_or_else(|_| "python".into());
        command = Command::new(python);
        command.args(["-m", "omnix.desktop_server", "--port", &PORT.to_string()]);
        command.env(
            "PYTHONPATH",
            std::env::var("OMNIX_PYTHONPATH").unwrap_or_else(|_| "../src".into()),
        );
    }
    // Publish the child under the same lock used by shutdown. Otherwise a
    // close racing with spawn can observe no child and leave a new orphan.
    let mut child_guard = state
        .child
        .lock()
        .map_err(|_| "backend lock poisoned".to_string())?;
    if state.stopping.load(Ordering::SeqCst) {
        return Err("backend is stopping".into());
    }
    // Keep disposable test profiles and managed workspace locations explicit
    // when launching a bundled worker.  Relying only on inherited process
    // state made packaged/native fixture runs silently fall back to the
    // user's default Brain and data directories on Windows.
    for key in ["OMNIX_DATA_DIR", "OMNIX_VAULT_DIR", "OMNIX_PYTHONPATH"] {
        if let Some(value) = std::env::var_os(key) {
            command.env(key, value);
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let child = command
        .env("OMNIX_IPC_TOKEN", &state.token)
        .spawn()
        .map_err(|e| format!("backend start failed: {e}"))?;
    let expected_pid = child.id();
    eprintln!("OMNI-X backend sidecar spawned with pid {expected_pid}");
    supervisor_log(&format!(
        "spawned backend pid={expected_pid} elapsed_ms={}",
        state.launched_at.elapsed().as_millis()
    ));
    *child_guard = Some(child);
    drop(child_guard);
    let health_poll_started = Instant::now();
    let deadline = health_poll_started + Duration::from_secs(30);
    while Instant::now() < deadline {
        if let Ok(value) = request(state, "GET", "/v1/health", None) {
            if let Some(actual_pid) = value["pid"].as_u64().map(|value| value as u32) {
                if process_is_owned_descendant(actual_pid, expected_pid) {
                    supervisor_log(&format!(
                        "health passed launcher_pid={expected_pid} backend_pid={actual_pid} elapsed_ms={}",
                        state.launched_at.elapsed().as_millis()
                    ));
                    if !state.stopping.load(Ordering::SeqCst) {
                        let _ = app.emit("backend-ready", ());
                    }
                    return Ok(());
                }
            }
            if value["pid"].as_u64() == Some(expected_pid as u64) {
                return Ok(());
            }
            supervisor_log(&format!(
                "health returned unexpected pid expected={expected_pid} actual={}",
                value["pid"]
            ));
        }
        let exit_status = state.child.lock().ok().and_then(|mut guard| {
            guard
                .as_mut()
                .and_then(|value| value.try_wait().ok().flatten())
        });
        if let Some(status) = exit_status {
            eprintln!("OMNI-X backend sidecar exited before health check with status {status}");
            supervisor_log(&format!(
                "backend pid={expected_pid} exited before health: {status}"
            ));
            discard_child(state);
            return Err("backend exited before authenticated health check".into());
        }
        // The packaged backend normally becomes ready within the first two
        // seconds. Observe that transition promptly without polling at 20 Hz
        // for the entire 30-second failure window.
        thread::sleep(if health_poll_started.elapsed() < Duration::from_secs(3) {
            Duration::from_millis(50)
        } else {
            Duration::from_millis(250)
        });
    }
    eprintln!("OMNI-X backend authenticated health check timed out");
    supervisor_log(&format!("health timeout pid={expected_pid}"));
    discard_child(state);
    Err("backend did not pass authenticated health check within the startup limit".into())
}

fn stop_owned_child(child: &mut Child) {
    if matches!(child.try_wait(), Ok(None)) {
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            let result = Command::new("taskkill")
                .args(["/PID", &child.id().to_string(), "/T", "/F"])
                .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
                .status();
            supervisor_log(&format!(
                "owned backend tree termination pid={} result={result:?}",
                child.id()
            ));
        }
    }
    // Child::kill uses the owned process handle, including if status probing failed.
    let _ = child.kill();
    let _ = child.wait();
}

fn begin_backend_shutdown(app: AppHandle) {
    let first_close = !app
        .state::<BackendState>()
        .stopping
        .swap(true, Ordering::SeqCst);
    supervisor_log("native window close requested; stopping backend startup and shutdown path");
    if first_close {
        let shutdown_app = app.clone();
        if let Err(error) = thread::Builder::new()
            .name("omnix-desktop-shutdown".into())
            .spawn(move || {
                shutdown_backend(&shutdown_app.state::<BackendState>());
                supervisor_log("requesting Tauri application exit after backend shutdown");
                shutdown_app
                    .state::<BackendState>()
                    .exiting
                    .store(true, Ordering::SeqCst);
                shutdown_app.exit(0);
                #[cfg(windows)]
                {
                    // The Windows runtime can retain the native window after
                    // accepting an exit request. Only after backend cleanup
                    // and an authorised exit, close the exact Tauri main HWND.
                    thread::sleep(Duration::from_secs(2));
                    close_owned_main_window_after_exit(&shutdown_app);
                }
            })
        {
            supervisor_log(&format!("could not start shutdown worker: {error}"));
            app.state::<BackendState>()
                .exiting
                .store(true, Ordering::SeqCst);
            app.exit(1);
        }
    }
}

#[cfg(windows)]
fn may_close_owned_main_window(
    exit_authorized: bool,
    thread: u32,
    owner: u32,
    current: u32,
    valid: bool,
) -> bool {
    exit_authorized && thread != 0 && owner == current && current != 0 && valid
}

#[cfg(windows)]
fn close_owned_main_window_after_exit(app: &AppHandle) {
    use windows_sys::Win32::{
        System::Threading::GetCurrentProcessId,
        UI::WindowsAndMessaging::{GetWindowThreadProcessId, IsWindow, PostMessageW},
    };
    let authorized = app.state::<BackendState>().exiting.load(Ordering::SeqCst);
    if !authorized {
        return;
    }
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    let Ok(hwnd) = window.hwnd() else {
        return;
    };
    let mut owner = 0;
    let accepted = unsafe {
        let thread = GetWindowThreadProcessId(hwnd.0, &mut owner);
        may_close_owned_main_window(
            authorized,
            thread,
            owner,
            GetCurrentProcessId(),
            IsWindow(hwnd.0) != 0,
        ) && PostMessageW(hwnd.0, WM_CLOSE_MESSAGE, 0, 0) != 0
    };
    supervisor_log(&format!("authorised main-window close fallback accepted={accepted}"));
}

fn should_prevent_native_close(exit_authorized: bool) -> bool {
    !exit_authorized
}

fn discard_child(state: &BackendState) {
    if let Ok(mut guard) = state.child.lock() {
        if let Some(mut child) = guard.take() {
            stop_owned_child(&mut child);
        }
    }
}

fn shutdown_backend(state: &BackendState) {
    state.stopping.store(true, Ordering::SeqCst);
    supervisor_log("shutdown requested");
    let request_result = request(state, "POST", "/v1/shutdown", Some(json!({})));
    supervisor_log(&format!(
        "backend shutdown endpoint completed success={}",
        request_result.is_ok()
    ));
    if let Ok(mut guard) = state.child.lock() {
        if let Some(mut child) = guard.take() {
            supervisor_log(&format!(
                "waiting for owned backend child pid={}",
                child.id()
            ));
            for _ in 0..100 {
                if child.try_wait().ok().flatten().is_some() {
                    supervisor_log("owned backend exited after shutdown request");
                    return;
                }
                thread::sleep(Duration::from_millis(50));
            }
            stop_owned_child(&mut child);
        } else {
            supervisor_log("shutdown found no published backend child");
        }
    } else {
        supervisor_log("shutdown could not acquire backend child lock");
    }
}

#[tauri::command]
fn frontend_ready(
    state: State<'_, BackendState>,
    response_end_ms: Option<u32>,
    dom_content_loaded_ms: Option<u32>,
    frame_ms: Option<u32>,
    entry_ready_ms: Option<u32>,
) {
    supervisor_log(&format!(
        "frontend animation frame elapsed_ms={}",
        state.launched_at.elapsed().as_millis()
    ));
    if let (Some(response), Some(dom), Some(frame)) =
        (response_end_ms, dom_content_loaded_ms, frame_ms)
    {
        // The renderer is not an authority for native launch timing. Accept
        // only bounded, monotonic, content-free page timing diagnostics.
        if response <= dom && dom <= frame && frame <= 120_000 {
            supervisor_log(&format!(
                "frontend page timing response_end_ms={response} dom_content_loaded_ms={dom} first_frame_ms={frame}"
            ));
            if let Some(entry) = entry_ready_ms.filter(|entry| valid_frontend_entry(response, dom, frame, *entry)) {
                supervisor_log(&format!(
                    "frontend entry timing entry_ready_ms={entry} entry_to_frame_ms={}",
                    frame - entry
                ));
            }
        }
    }
}

fn valid_frontend_entry(response: u32, dom: u32, frame: u32, entry: u32) -> bool {
    response <= entry && entry <= dom && dom <= frame && frame <= 120_000
}

#[tauri::command]
fn frontend_chat_ready(state: State<'_, BackendState>) {
    supervisor_log(&format!(
        "frontend chat composer ready elapsed_ms={}",
        state.launched_at.elapsed().as_millis()
    ));
}

#[tauri::command]
async fn backend_status(app: AppHandle) -> Result<BackendStatus, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        match request(&state, "GET", "/v1/health", None) {
            Ok(value) => BackendStatus {
                connected: value["status"] == "ok",
                endpoint: format!("127.0.0.1:{PORT}"),
                version: value["version"].as_str().map(String::from),
                error: None,
            },
            Err(error) => BackendStatus {
                connected: false,
                endpoint: format!("127.0.0.1:{PORT}"),
                version: None,
                error: Some(error),
            },
        }
    })
    .await
    .map_err(|_| "Status worker stopped unexpectedly".to_string())
}

fn valid_writing_style(style: &Value) -> bool {
    let Some(profile) = style.as_object() else { return false; };
    if profile.len() != 5
        || profile.get("version").and_then(Value::as_u64) != Some(1)
    {
        return false;
    }
    let allowed = [
        ("sentence_length", &["short", "mixed", "long"][..]),
        ("formatting", &["prose", "mixed", "bullets"][..]),
        ("voice", &["neutral", "first-person"][..]),
        ("contractions", &["rare", "some"][..]),
    ];
    allowed.iter().all(|(key, values)| {
        profile.get(*key).and_then(Value::as_str).is_some_and(|value| values.contains(&value))
    })
}

#[tauri::command]
// Tauri exposes this established desktop invoke as a flat object; keep its
// fields explicit so the IPC contract stays schema-readable at the boundary.
#[allow(clippy::too_many_arguments)]
async fn backend_chat(
    prompt: String,
    session_id: Option<String>,
    stream_id: String,
    plan_usage_confirmed: bool,
    plan_account_id: Option<String>,
    communication_preference: Option<String>,
    writing_style: Option<Value>,
    instruction_selection: Option<Value>,
    reasoning_effort: Option<String>,
    queue_policy_sha256: Option<String>,
    ephemeral_session: bool,
    app: AppHandle,
) -> Result<Value, String> {
    if prompt.trim().is_empty() {
        return Err("prompt is required".into());
    }
    if communication_preference.as_deref().is_some_and(|value| !matches!(value, "concise" | "balanced" | "detailed")) {
        return Err("communication preference must be concise, balanced or detailed".into());
    }
    if writing_style.as_ref().is_some_and(|value| !valid_writing_style(value)) {
        return Err("writing style profile contains unsupported values".into());
    }
    if let Some(value) = instruction_selection.as_ref() {
        let valid = value.as_object().is_some_and(|object| {
            object.len() == 2 && object.get("scope").and_then(Value::as_array).is_some_and(|scope| {
                scope.len() <= 5 && scope.iter().all(|part| part.as_str().is_some_and(|name| {
                    !name.is_empty() && name.len() <= 80 && name.trim() == name && name.bytes().all(|byte|
                        byte.is_ascii_lowercase() || byte.is_ascii_digit() || b"_. -".contains(&byte))
                }))
            }) && object.get("resolution_sha256").and_then(Value::as_str).is_some_and(|digest|
                digest.len() == 64 && digest.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()))
        });
        if !valid {
            return Err("invalid instruction selection".into());
        }
    }
    if reasoning_effort.as_deref().is_some_and(|value| !matches!(value, "low" | "medium" | "high")) {
        return Err("reasoning effort must be low, medium or high".into());
    }
    if queue_policy_sha256.as_ref().is_some_and(|value| value.len() != 64 ||
        !value.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))) {
        return Err("invalid queue policy binding".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(
            &state,
            "POST",
            "/v1/chat",
            Some(
                json!({"prompt": prompt, "session_id": session_id, "stream_id": stream_id,
                        "plan_usage_confirmed": plan_usage_confirmed, "plan_account_id": plan_account_id,
                        "communication_preference": communication_preference,
                        "writing_style": writing_style,
                        "instruction_selection": instruction_selection,
                        "reasoning_effort": reasoning_effort,
                        "queue_policy_sha256": queue_policy_sha256,
                        "ephemeral_session": ephemeral_session}),
            ),
        )
    })
    .await
    .map_err(|_| "Chat worker stopped unexpectedly".to_string())?
}

#[tauri::command]
async fn backend_chat_stream(stream_id: String, app: AppHandle) -> Result<Value, String> {
    if stream_id.is_empty()
        || stream_id.len() > 80
        || !stream_id
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_')
    {
        return Err("invalid stream identifier".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(
            &state,
            "GET",
            &format!("/v1/chat/stream?id={stream_id}"),
            None,
        )
    })
    .await
    .map_err(|_| "Stream worker stopped unexpectedly".to_string())?
}

macro_rules! blocking_backend_command {
    ($name:ident ($($arg:ident: $kind:ty),* $(,)?) $state:ident $body:expr) => {
        #[tauri::command]
        // These commands retain explicit flat invoke fields as the desktop IPC
        // contract; each body still validates untrusted inputs server-side.
        #[allow(clippy::too_many_arguments)]
        async fn $name($($arg: $kind,)* app: AppHandle) -> Result<Value, String> {
            tauri::async_runtime::spawn_blocking(move || {
                let $state = app.state::<BackendState>();
                $body
            })
            .await
            .map_err(|_| "Backend worker stopped unexpectedly".to_string())?
        }
    };
}

blocking_backend_command! {
    backend_council_preview(mode: String, models: Vec<String>) state {
        if models.len() > 5 || models.iter().any(|model| model.trim().is_empty() || model.len() > 200) {
            return Err("invalid Council preview".into());
        }
        request(&state, "POST", "/v1/council/preview", Some(json!({ "mode": mode, "models": models })))
    }
}

blocking_backend_command! {
    backend_council(
        prompt: String,
        mode: String,
        models: Vec<String>,
        session_id: Option<String>,
        source_ids: Vec<String>,
        ephemeral_session: bool,
    ) state {
        if prompt.trim().is_empty() || models.len() > 5 || source_ids.len() > 5 {
            return Err("invalid Council request".into());
        }
        request(
            &state,
            "POST",
            "/v1/council",
            Some(json!({
                "prompt": prompt, "mode": mode, "models": models, "session_id": session_id, "source_ids": source_ids, "ephemeral_session": ephemeral_session
            })),
        )
    }
}

#[tauri::command]
async fn backend_stop(app: AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(&state, "POST", "/v1/stop", Some(json!({})))
    })
    .await
    .map_err(|_| "Stop worker stopped unexpectedly".to_string())?
}

#[tauri::command]
async fn backend_approvals(app: AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(&state, "GET", "/v1/approvals", None)
    })
    .await
    .map_err(|_| "Approval worker stopped unexpectedly".to_string())?
}

blocking_backend_command! {
    backend_approval_decide(
        id: String,
        decision: String,
    ) state {
        if decision != "approve" && decision != "reject" {
            return Err("invalid approval decision".into());
        }
        request(
            &state,
            "POST",
            &format!("/v1/approvals/{id}"),
            Some(json!({"decision": decision})),
        )
    }
}

blocking_backend_command! {
    backend_settings() state {
        request(&state, "GET", "/v1/settings", None)
    }
}

blocking_backend_command! {
    backend_diagnostics() state {
        request(&state, "GET", "/v1/diagnostics", None)
    }
}

blocking_backend_command! {
    backend_nemotron_local_catalogue() state {
        request(&state, "GET", "/v1/provider/nemotron-local/catalogue", None)
    }
}

blocking_backend_command! {
    backend_models() state {
        request(&state, "GET", "/v1/models", None)
    }
}

blocking_backend_command! {
    backend_model_routing_preview() state {
        request(&state, "GET", "/v1/models/routing-preview", None)
    }
}

blocking_backend_command! {
    backend_model_tool_probe(model: String, scope: String, confirmed: bool) state {
        if !confirmed || model.trim() != model || model.is_empty() || model.len() > 200
            || scope.len() != 64 || !scope.bytes().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()) {
            return Err("A confirmed exact model is required".into());
        }
        request(&state, "POST", "/v1/models/tool-probe", Some(json!({"model": model, "scope": scope, "confirmed": true})))
    }
}

blocking_backend_command! {
    backend_set_model(
        model: String,
    ) state {
        if model.trim().is_empty() || model.len() > 200 {
            return Err("model is invalid".into());
        }
        request(
            &state,
            "POST",
            "/v1/settings",
            Some(json!({"model": model})),
        )
    }
}

blocking_backend_command! {
    backend_set_provider(
        provider: String,
    ) state {
        if provider.trim().is_empty() || provider.len() > 80 {
            return Err("provider is invalid".into());
        }
        request(&state, "POST", "/v1/settings", Some(json!({"provider": provider})))
    }
}

blocking_backend_command! {
    backend_set_nemotron_local_endpoint(endpoint: String, alias: Option<String>, confirmed: Option<bool>) state {
        if endpoint.len() > 80 || !endpoint.starts_with("http://") || alias.as_ref().is_some_and(|value| value.len() > 200) {
            return Err("local Nemotron endpoint is invalid".into());
        }
        let body = match alias {
            Some(alias) => json!({"endpoint": endpoint, "alias": alias, "confirmed": confirmed.unwrap_or(false)}),
            None => json!({"endpoint": endpoint}),
        };
        request(&state, "POST", "/v1/provider/nemotron-local/endpoint", Some(body))
    }
}

blocking_backend_command! {
    backend_set_nemotron_local_thinking(endpoint: String, model: String, thinking: String, confirmed: bool) state {
        if endpoint.len() > 80 || model.len() > 200 || !matches!(thinking.as_str(), "default" | "on" | "off") || !confirmed {
            return Err("local Nemotron thinking review is invalid".into());
        }
        request(&state, "POST", "/v1/provider/nemotron-local/thinking", Some(json!({
            "endpoint": endpoint, "model": model, "thinking": thinking, "confirmed": confirmed
        })))
    }
}

blocking_backend_command! {
    backend_set_nemotron_local_usage(endpoint: String, model: String, enabled: bool, confirmed: bool) state {
        if endpoint.len() > 80 || model.len() > 200 || !confirmed {
            return Err("local Nemotron usage review is invalid".into());
        }
        request(&state, "POST", "/v1/provider/nemotron-local/usage", Some(json!({
            "endpoint": endpoint, "model": model, "enabled": enabled, "confirmed": confirmed
        })))
    }
}

blocking_backend_command! {
    backend_provider_credentials() state {
        request(&state, "GET", "/v1/provider/credentials", None)
    }
}

blocking_backend_command! {
    backend_provider_credential_action(
        provider: String,
        action: String,
        credential: Option<String>,
    ) state {
        if provider.trim().is_empty() || provider.len() > 80 || !["store", "remove"].contains(&action.as_str()) || credential.as_ref().is_some_and(|value| value.len() > 8192) {
            return Err("provider credential request is invalid".into());
        }
        let payload = if action == "store" {
            let Some(credential) = credential else { return Err("provider credential is required".into()) };
            json!({"provider": provider, "action": action, "credential": credential})
        } else {
            if credential.is_some() { return Err("credential is not accepted for removal".into()); }
            json!({"provider": provider, "action": action})
        };
        request(&state, "POST", "/v1/provider/credentials", Some(payload))
    }
}

blocking_backend_command! {
    backend_set_mode(
        mode: String,
    ) state {
        if !["FREE", "SMART", "PERFORMANCE"].contains(&mode.as_str()) {
            return Err("mode is invalid".into());
        }
        request(&state, "POST", "/v1/settings", Some(json!({"mode": mode})))
    }
}

blocking_backend_command! {
    backend_set_workspace_runtime(
        provider: String,
        model: String,
        mode: String,
        preference: String,
    ) state {
        if provider.trim().is_empty() || provider.len() > 80 {
            return Err("provider is invalid".into());
        }
        if model.trim().is_empty() || model.len() > 200 {
            return Err("model is invalid".into());
        }
        if !["FREE", "SMART", "PERFORMANCE"].contains(&mode.as_str()) {
            return Err("mode is invalid".into());
        }
        if !["standard", "creative", "open"].contains(&preference.as_str()) {
            return Err("content preference is invalid".into());
        }
        request(
            &state,
            "POST",
            "/v1/settings",
            Some(json!({
                "provider": provider,
                "model": model,
                "mode": mode,
                "content_preference": preference
            })),
        )
    }
}

blocking_backend_command! {
    backend_backup_notes(
        action: String, archive: String, passphrase: String, note_path: Option<String>,
        note_sha256: Option<String>, destination: Option<String>, confirmed: Option<bool>,
        notes: Option<Vec<serde_json::Value>>,
    ) state {
        let valid_note = note_path.as_ref().is_some_and(|s| !s.is_empty() && s.len() <= 400);
        let valid_hash = note_sha256.as_ref().is_some_and(|s| s.len() == 64
            && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()));
        let valid_destination = destination.as_ref().is_some_and(|s| !s.is_empty() && s.len() <= 400);
        let valid_action = match action.as_str() {
            "list" => note_path.is_none() && note_sha256.is_none() && destination.is_none() && confirmed.is_none() && notes.is_none(),
            "inspect" => valid_note && valid_hash && destination.is_none() && confirmed.is_none() && notes.is_none(),
            "inspect_many" => note_path.is_none() && note_sha256.is_none() && destination.is_none() && confirmed.is_none()
                && notes.as_ref().is_some_and(|items| (1..=10).contains(&items.len()) && items.iter().all(|item| {
                    item.as_object().is_some_and(|obj| obj.len() == 2
                        && obj.get("path").and_then(|v| v.as_str()).is_some_and(|s| !s.is_empty() && s.len() <= 400)
                        && obj.get("sha256").and_then(|v| v.as_str()).is_some_and(|s| s.len() == 64
                            && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())))
                })),
            "restore" => valid_note && valid_hash && valid_destination && confirmed == Some(true) && notes.is_none(),
            _ => false,
        };
        if !valid_action || archive.is_empty() || archive.len() > 400
            || !(12..=1024).contains(&passphrase.chars().count()) {
            return Err("Invalid backup note request.".into());
        }
        let mut body = json!({"action": action, "archive": archive, "passphrase": passphrase});
        if let Some(path) = note_path { body["note_path"] = json!(path); }
        if let Some(hash) = note_sha256 { body["note_sha256"] = json!(hash); }
        if let Some(path) = destination { body["destination"] = json!(path); }
        if let Some(value) = confirmed { body["confirmed"] = json!(value); }
        if let Some(items) = notes { body["notes"] = json!(items); }
        request(&state, "POST", "/v1/backup/notes", Some(body))
    }
}

blocking_backend_command! {
    backend_backup_session_differences(archive: String, passphrase: String, offset: usize,
        archive_sha256: Option<String>, current_sha256: Option<String>) state {
        let valid_hash = |s: &str| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if archive.is_empty() || archive.len() > 400 || !(12..=1024).contains(&passphrase.chars().count())
            || offset > 200_000 || !offset.is_multiple_of(50)
            || archive_sha256.is_some() != current_sha256.is_some() || (offset > 0 && archive_sha256.is_none())
            || archive_sha256.as_ref().is_some_and(|s| !valid_hash(s))
            || current_sha256.as_ref().is_some_and(|s| !valid_hash(s))
        {
            return Err("invalid session comparison".into());
        }
        let mut body = json!({"archive": archive, "passphrase": passphrase, "offset": offset});
        if let (Some(a), Some(b)) = (archive_sha256, current_sha256) {
            body["archive_sha256"] = json!(a);
            body["current_sha256"] = json!(b);
        }
        request(&state, "POST", "/v1/backup/session-differences", Some(body))
    }
}

blocking_backend_command! {
    backend_backup_compare(archive_a: String, archive_b: String, passphrase_a: String,
        passphrase_b: String, offset: usize, sha256_a: Option<String>, sha256_b: Option<String>) state {
        let valid_password = |s: &str| (12..=1024).contains(&s.chars().count());
        let valid_hash = |s: &str| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if archive_a.is_empty() || archive_a.len() > 400 || archive_b.is_empty() || archive_b.len() > 400
            || !valid_password(&passphrase_a) || !valid_password(&passphrase_b)
            || offset > 2000 || !offset.is_multiple_of(50) || sha256_a.is_some() != sha256_b.is_some()
            || (offset > 0 && sha256_a.is_none())
            || sha256_a.as_ref().is_some_and(|s| !valid_hash(s))
            || sha256_b.as_ref().is_some_and(|s| !valid_hash(s))
        {
            return Err("invalid archive comparison".into());
        }
        let mut body = json!({"archive_a": archive_a, "archive_b": archive_b,
            "passphrase_a": passphrase_a, "passphrase_b": passphrase_b, "offset": offset});
        if let (Some(a), Some(b)) = (sha256_a, sha256_b) {
            body["sha256_a"] = json!(a);
            body["sha256_b"] = json!(b);
        }
        request(&state, "POST", "/v1/backup/compare", Some(body))
    }
}

blocking_backend_command! {
    backend_backup_rekey(action: String, archive: String, old_passphrase: String,
        destination: Option<String>, new_passphrase: Option<String>, archive_sha256: Option<String>,
        confirmed: Option<bool>) state {
        let valid_password = |s: &str| (12..=1024).contains(&s.chars().count());
        let valid_hash = |s: &str| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if archive.is_empty() || archive.len() > 400 || !valid_password(&old_passphrase) {
            return Err("invalid archive rotation request".into());
        }
        let mut body = json!({"action": action, "archive": archive, "old_passphrase": old_passphrase});
        match action.as_str() {
            "preview" if destination.is_none() && new_passphrase.is_none() && archive_sha256.is_none() && confirmed.is_none() => {},
            "create" => {
                let Some(destination) = destination else { return Err("new archive path required".into()); };
                let Some(password) = new_passphrase else { return Err("new passphrase required".into()); };
                let Some(hash) = archive_sha256 else { return Err("review fingerprint required".into()); };
                if destination.is_empty() || destination.len() > 400 || !valid_password(&password) || !valid_hash(&hash) || confirmed != Some(true) {
                    return Err("invalid archive rotation confirmation".into());
                }
                body["destination"] = json!(destination);
                body["new_passphrase"] = json!(password);
                body["archive_sha256"] = json!(hash);
                body["confirmed"] = json!(true);
            },
            _ => return Err("invalid archive rotation action".into()),
        }
        request(&state, "POST", "/v1/backup/rekey", Some(body))
    }
}

blocking_backend_command! {
    backend_backup_export(
        destination: String,
        passphrase: String,
        confirmed: bool,
    ) state {
        if !confirmed || destination.is_empty() || destination.len() > 400
            || !(12..=1024).contains(&passphrase.chars().count())
        {
            return Err("invalid backup export request".into());
        }
        request(&state, "POST", "/v1/backup/export", Some(json!({
            "destination": destination, "passphrase": passphrase, "confirmed": confirmed
        })))
    }
}

blocking_backend_command! {
    backend_backup_stage(
        archive: String,
        destination: String,
        passphrase: String,
        confirmed: bool,
    ) state {
        if !confirmed || archive.is_empty() || archive.len() > 400
            || destination.is_empty() || destination.len() > 400
            || !(12..=1024).contains(&passphrase.chars().count())
        {
            return Err("invalid recovery staging request".into());
        }
        request(&state, "POST", "/v1/backup/stage", Some(json!({
            "archive": archive, "destination": destination,
            "passphrase": passphrase, "confirmed": confirmed
        })))
    }
}

blocking_backend_command! {
    backend_backup_verify_stage(archive: String, stage: String, passphrase: String) state {
        if archive.is_empty() || archive.len() > 400 || stage.is_empty() || stage.len() > 400
            || !(12..=1024).contains(&passphrase.chars().count())
        {
            return Err("invalid stage verification request".into());
        }
        request(&state, "POST", "/v1/backup/verify-stage", Some(json!({
            "archive": archive, "stage": stage, "passphrase": passphrase
        })))
    }
}

blocking_backend_command! {
    backend_backup_stage_diagnose(
        archive: String, stage: String, passphrase: String, offset: u32, snapshot: Option<String>
    ) state {
        if archive.is_empty() || archive.len() > 400 || stage.is_empty() || stage.len() > 400
            || !(12..=1024).contains(&passphrase.chars().count()) || offset > 1000 || !offset.is_multiple_of(50)
            || (offset != 0 && snapshot.is_none())
            || snapshot.as_ref().is_some_and(|s| s.len() != 64 || !s.bytes().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()))
        {
            return Err("invalid stage diagnosis request".into());
        }
        let mut body = json!({"archive": archive, "stage": stage, "passphrase": passphrase, "offset": offset});
        if let Some(value) = snapshot { body["snapshot"] = json!(value); }
        request(&state, "POST", "/v1/backup/diagnose-stage", Some(body))
    }
}

blocking_backend_command! {
    backend_backup_review(
        archive: String,
        stage: String,
        passphrase: String,
        rollback: Option<String>,
        rollback_passphrase: Option<String>,
    ) state {
        if archive.is_empty() || archive.len() > 400 || stage.is_empty() || stage.len() > 400
            || !(12..=1024).contains(&passphrase.chars().count())
            || rollback.as_ref().is_some_and(|s| s.is_empty() || s.len() > 400)
            || rollback_passphrase.as_ref().is_some_and(|s| !(12..=1024).contains(&s.chars().count()))
            || rollback.is_some() != rollback_passphrase.is_some()
        {
            return Err("invalid recovery review".into());
        }
        let mut body = json!({"archive": archive, "stage": stage, "passphrase": passphrase});
        if let (Some(path), Some(secret)) = (rollback, rollback_passphrase) {
            body["rollback"] = json!(path);
            body["rollback_passphrase"] = json!(secret);
        }
        request(&state, "POST", "/v1/backup/review", Some(body))
    }
}

blocking_backend_command! {
    backend_brain_notes() state {
        request(&state, "GET", "/v1/brain/notes", None)
    }
}

blocking_backend_command! {
    backend_brain_graph() state {
        request(&state, "GET", "/v1/brain/graph", None)
    }
}

blocking_backend_command! {
    backend_brain_canvas() state {
        request(&state, "GET", "/v1/brain/canvas", None)
    }
}

blocking_backend_command! {
    backend_brain_save_canvas(
        canvas: Value,
    ) state {
        if !canvas.is_object() {
            return Err("canvas payload is invalid".into());
        }
        request(&state, "POST", "/v1/brain/canvas", Some(canvas))
    }
}

blocking_backend_command! {
    backend_memory_suggestions() state {
        request(&state, "GET", "/v1/memory/suggestions", None)
    }
}

blocking_backend_command! {
    backend_memory_decide(
        id: String,
        state: String,
        key: Option<String>,
        value: Option<String>,
    ) backend {
        if id.trim().is_empty()
            || id.len() > 100
            || !["approved", "rejected", "deleted"].contains(&state.as_str())
        {
            return Err("memory decision is invalid".into());
        }
        request(
            &backend,
            "POST",
            &format!("/v1/memory/suggestions/{id}"),
            Some(json!({"state": state, "key": key, "value": value})),
        )
    }
}

blocking_backend_command! {
    backend_brain_search(
        query: String,
    ) state {
        if query.trim().is_empty() || query.len() > 200 {
            return Err("search query is invalid".into());
        }
        request(
            &state,
            "GET",
            &format!("/v1/brain/search?q={}", encode_query(&query)),
            None,
        )
    }
}

blocking_backend_command! {
    backend_brain_semantic_search(
        query: String,
    ) state {
        if query.trim().is_empty() || query.len() > 200 {
            return Err("search query is invalid".into());
        }
        request(
            &state,
            "GET",
            &format!("/v1/brain/semantic-search?q={}", encode_query(&query)),
            None,
        )
    }
}

blocking_backend_command! {
    backend_brain_universal_search(
        query: String,
    ) state {
        if query.trim().is_empty() || query.len() > 200 {
            return Err("search query is invalid".into());
        }
        request(
            &state,
            "GET",
            &format!("/v1/brain/universal-search?q={}", encode_query(&query)),
            None,
        )
    }
}

blocking_backend_command! {
    backend_brain_note_search_page(query: String, offset: u32, snapshot: Option<String>, extended: Option<bool>) state {
        let limit = if extended == Some(true) { 10000 } else { 1000 };
        if query.trim().is_empty() || query.chars().count() > 200 || offset > limit
            || (offset != 0 && snapshot.is_none())
            || snapshot.as_ref().is_some_and(|s| s.len() != 64 || !s.bytes().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()))
        {
            return Err("invalid Brain search page".into());
        }
        let mut body = json!({"query": query, "offset": offset});
        if let Some(value) = snapshot { body["snapshot"] = json!(value); }
        if let Some(value) = extended { body["extended"] = json!(value); }
        request(&state, "POST", "/v1/brain/search-page", Some(body))
    }
}

blocking_backend_command! {
    backend_brain_inspect(
        path: String,
    ) state {
        request(
            &state,
            "GET",
            &format!("/v1/brain/note/inspect?path={}", encode_query(&path)),
            None,
        )
    }
}

blocking_backend_command! {
    backend_brain_note(
        path: String,
    ) state {
        request(
            &state,
            "GET",
            &format!("/v1/brain/note?path={}", encode_query(&path)),
            None,
        )
    }
}

blocking_backend_command! {
    backend_brain_save(
        path: String,
        content: String,
    ) state {
        request(
            &state,
            "POST",
            "/v1/brain/notes",
            Some(json!({"path": path, "content": content})),
        )
    }
}

blocking_backend_command! {
    backend_brain_create(path: String, content: String) state {
        request(&state, "POST", "/v1/brain/notes/create", Some(json!({"path": path, "content": content})))
    }
}

blocking_backend_command! {
    backend_brain_attachments() state {
        request(&state, "GET", "/v1/brain/attachments", None)
    }
}

blocking_backend_command! {
    backend_screen_clipboard_ocr(data: String) state {
        if data.len() > 950_000 {
            return Err("Clipboard image exceeds the local review limit".into());
        }
        request(&state, "POST", "/v1/screen/clipboard/ocr", Some(json!({"data": data})))
    }
}

blocking_backend_command! {
    backend_screen_ocr_prerequisites() state {
        request(&state, "GET", "/v1/screen/ocr/prerequisites", None)
    }
}

blocking_backend_command! {
    backend_brain_history(
        path: String,
    ) state {
        request(
            &state,
            "GET",
            &format!("/v1/brain/history?path={}", encode_query(&path)),
            None,
        )
    }
}

blocking_backend_command! {
    backend_brain_history_version(path: String, version: String) state {
        request(&state, "GET", &format!("/v1/brain/history/version?path={}&version={}", encode_query(&path), encode_query(&version)), None)
    }
}

blocking_backend_command! {
    backend_brain_from_session(
        session_id: String,
        path: String,
    ) state {
        request(
            &state,
            "POST",
            "/v1/brain/from-session",
            Some(json!({"session_id": session_id, "path": path})),
        )
    }
}

blocking_backend_command! {
    backend_brain_document(
        path: String,
        allow_ocr: bool,
    ) state {
        request(
            &state,
            "GET",
            &format!(
                "/v1/brain/document?path={}&ocr={}",
                encode_query(&path),
                if allow_ocr { 1 } else { 0 }
            ),
            None,
        )
    }
}

blocking_backend_command! {
    backend_brain_import_conversations(path: String, offset: u32) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) {
            return Err("choose a bounded ChatGPT conversations.json or export ZIP path".into());
        }
        if offset > 10_000 || !offset.is_multiple_of(200) {
            return Err("conversation preview page is invalid".into());
        }
        request(&state, "GET", &format!("/v1/brain/import/conversations?path={}&offset={offset}", encode_query(&path)), None)
    }
}

blocking_backend_command! {
    backend_brain_search_message_pages(path: String, conversation_id: String, source_sha256: String, query: String, offset: usize) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            conversation_id.is_empty() || conversation_id.len() > 220 || conversation_id.chars().any(char::is_control) ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) ||
            query.chars().count() > 80 || !(3..=80).contains(&query.trim().chars().count()) || query.chars().any(char::is_control) ||
            offset > 25_000 || !offset.is_multiple_of(50) {
            return Err("message search request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/search-message-pages", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256, "query": query, "offset": offset
        })))
    }
}

blocking_backend_command! {
    backend_brain_search_visible_conversations(path: String, source_sha256: String, query: String, offset: usize) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) ||
            query.chars().count() > 80 || !(3..=80).contains(&query.trim().chars().count()) || query.chars().any(char::is_control) || offset > 10_000 || !offset.is_multiple_of(50) {
            return Err("conversation search request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/search-visible", Some(json!({
            "path": path, "source_sha256": source_sha256, "query": query, "offset": offset
        })))
    }
}

blocking_backend_command! {
    backend_brain_conversation_coverage(path: String, source_sha256: String) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) {
            return Err("conversation coverage request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/coverage", Some(json!({
            "path": path, "source_sha256": source_sha256
        })))
    }
}

blocking_backend_command! {
    backend_brain_search_conversations(path: String, source_sha256: String, query: String, offset: usize) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) ||
            !(2..=80).contains(&query.trim().chars().count()) || query.chars().any(char::is_control) || offset > 10_000 || !offset.is_multiple_of(50) {
            return Err("conversation title search request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/search", Some(json!({
            "path": path, "source_sha256": source_sha256, "query": query, "offset": offset
        })))
    }
}

blocking_backend_command! {
    backend_brain_locate_reviewed_conversation(path: String, source_sha256: String, content_sha256: String) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            [&source_sha256, &content_sha256].iter().any(|hash| hash.len() != 64 ||
                !hash.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())) {
            return Err("conversation recovery lookup request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/locate-reviewed", Some(json!({
            "path": path, "source_sha256": source_sha256, "content_sha256": content_sha256
        })))
    }
}

blocking_backend_command! {
    backend_brain_inspect_message_fragment(path: String, conversation_id: String, source_sha256: String, index: u32, offset: u32) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            conversation_id.trim().is_empty() || conversation_id.len() > 220 || index >= 100_000 ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) ||
            offset > 25_000_000 || !offset.is_multiple_of(8_000) {
            return Err("visible message fragment request is invalid".into());
        }
        request(&state, "GET", &format!("/v1/brain/import/conversations/message-fragment?path={}&conversation_id={}&source_sha256={}&index={}&offset={}",
            encode_query(&path), encode_query(&conversation_id), encode_query(&source_sha256), index, offset), None)
    }
}

blocking_backend_command! {
    backend_brain_inspect_complete_part(path: String, conversation_id: String, source_sha256: String, part: u32) state {
        let valid_hash = |hash: &str| hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip"))
            || conversation_id.trim().is_empty() || conversation_id.len() > 220 || !valid_hash(&source_sha256) || part >= 40 {
            return Err("multipart review request is invalid".into());
        }
        request(&state, "GET", &format!("/v1/brain/import/conversations/complete-part?path={}&conversation_id={}&source_sha256={}&part={}",
            encode_query(&path), encode_query(&conversation_id), encode_query(&source_sha256), part), None)
    }
}

blocking_backend_command! {
    backend_brain_import_complete_part(path: String, conversation_id: String, source_sha256: String, part: u32,
        note_sha256: String, destination: String) state {
        let valid_hash = |hash: &str| hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip"))
            || conversation_id.trim().is_empty() || conversation_id.len() > 220 || !valid_hash(&source_sha256)
            || !valid_hash(&note_sha256) || part >= 40 || destination.trim().is_empty() || destination.len() > 400 {
            return Err("multipart import request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/complete-part", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256,
            "part": part, "note_sha256": note_sha256, "destination": destination
        })))
    }
}

blocking_backend_command! {
    backend_brain_inspect_message_window(path: String, conversation_id: String, source_sha256: String, offset: u32) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            conversation_id.trim().is_empty() || conversation_id.len() > 220 ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) ||
            offset > 100_000 || !offset.is_multiple_of(4) {
            return Err("visible message review request is invalid".into());
        }
        request(&state, "GET", &format!("/v1/brain/import/conversations/message-window?path={}&conversation_id={}&source_sha256={}&offset={}",
            encode_query(&path), encode_query(&conversation_id), encode_query(&source_sha256), offset), None)
    }
}

blocking_backend_command! {
    backend_brain_import_migration_branch(path: String, conversation_id: String, source_sha256: String,
        branch_id: String, content_sha256: String, destination: String) state {
        let valid_hash = |s: &str| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip"))
            || conversation_id.trim().is_empty() || conversation_id.len() > 220
            || !valid_hash(&source_sha256) || !valid_hash(&branch_id) || !valid_hash(&content_sha256)
            || destination.trim().is_empty() || destination.len() > 400
        {
            return Err("invalid branch import".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/branches/import", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256,
            "branch_id": branch_id, "content_sha256": content_sha256, "destination": destination
        })))
    }
}

blocking_backend_command! {
    backend_brain_migration_branches(action: String, path: String, conversation_id: String,
        source_sha256: String, branch_id: Option<String>) state {
        let valid_hash = |s: &str| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip"))
            || conversation_id.trim().is_empty() || conversation_id.len() > 220 || !valid_hash(&source_sha256)
            || !matches!(action.as_str(), "list" | "preview")
            || (action == "list" && branch_id.is_some())
            || (action == "preview" && !branch_id.as_ref().is_some_and(|s| valid_hash(s)))
        {
            return Err("invalid branch review".into());
        }
        let mut body = json!({"action": action, "path": path, "conversation_id": conversation_id,
            "source_sha256": source_sha256});
        if let Some(id) = branch_id { body["branch_id"] = json!(id); }
        request(&state, "POST", "/v1/brain/import/conversations/branches", Some(body))
    }
}

blocking_backend_command! {
    backend_brain_inspect_conversation(path: String, conversation_id: String, source_sha256: String) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            conversation_id.trim().is_empty() || conversation_id.len() > 220 ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return Err("conversation review request is invalid".into());
        }
        request(&state, "GET", &format!("/v1/brain/import/conversations/full?path={}&conversation_id={}&source_sha256={}",
            encode_query(&path), encode_query(&conversation_id), encode_query(&source_sha256)), None)
    }
}

blocking_backend_command! {
    backend_brain_find_conversation_duplicates(path: String, conversation_id: String, source_sha256: String, folder: String) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            conversation_id.trim().is_empty() || conversation_id.len() > 220 ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase()) ||
            folder.len() > 360 {
            return Err("conversation duplicate review request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/duplicates", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256, "folder": folder
        })))
    }
}

blocking_backend_command! {
    backend_brain_inspect_markdown(path: String) state {
        if path.trim().is_empty() || path.len() > 400 || !path.to_ascii_lowercase().ends_with(".md") {
            return Err("choose one Markdown (.md) file from the workspace".into());
        }
        request(&state, "GET", &format!("/v1/brain/import/markdown?path={}", encode_query(&path)), None)
    }
}

blocking_backend_command! {
    backend_brain_inspect_markdown_page(path: String, offset: u32, source_sha256: String) state {
        if path.trim().is_empty() || path.len() > 400 || !path.to_ascii_lowercase().ends_with(".md") ||
            offset > 5_000_000 || !offset.is_multiple_of(8_000) ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return Err("Markdown review page is invalid".into());
        }
        request(&state, "GET", &format!("/v1/brain/import/markdown?path={}&offset={offset}&source_sha256={}",
            encode_query(&path), encode_query(&source_sha256)), None)
    }
}

blocking_backend_command! {
    backend_brain_inspect_markdown_selection(
        path: String, source_sha256: String, first_page: u32, last_page: u32, pages: Option<Vec<u32>>,
    ) state {
        if path.trim().is_empty() || path.len() > 400 || !path.to_ascii_lowercase().ends_with(".md")
            || source_sha256.len() != 64 || !source_sha256.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
            || first_page == 0 || last_page < first_page || last_page > 625
            || pages.as_ref().map_or(last_page - first_page >= 10, |p| p.is_empty() || p.len() > 10
                || p.first() != Some(&first_page) || p.last() != Some(&last_page)
                || p.windows(2).any(|pair| pair[0] >= pair[1]))
        {
            return Err("Markdown selection request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/markdown/selection/inspect", Some(json!({
            "path": path, "source_sha256": source_sha256, "first_page": first_page, "last_page": last_page, "pages": pages
        })))
    }
}

blocking_backend_command! {
    backend_brain_import_markdown_selection(
        path: String, source_sha256: String, first_page: u32, last_page: u32, pages: Option<Vec<u32>>,
        note_sha256: String, destination: String,
    ) state {
        if path.trim().is_empty() || path.len() > 400 || !path.to_ascii_lowercase().ends_with(".md")
            || source_sha256.len() != 64 || !source_sha256.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
            || note_sha256.len() != 64 || !note_sha256.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
            || first_page == 0 || last_page < first_page || last_page > 625
            || pages.as_ref().map_or(last_page - first_page >= 10, |p| p.is_empty() || p.len() > 10
                || p.first() != Some(&first_page) || p.last() != Some(&last_page)
                || p.windows(2).any(|pair| pair[0] >= pair[1]))
            || destination.trim().is_empty() || destination.len() > 400
        {
            return Err("Markdown selection import is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/markdown/selection", Some(json!({
            "path": path, "source_sha256": source_sha256, "first_page": first_page, "last_page": last_page, "pages": pages,
            "note_sha256": note_sha256, "destination": destination
        })))
    }
}

blocking_backend_command! {
    backend_brain_import_markdown(path: String, source_sha256: String, destination: String) state {
        if path.trim().is_empty() || path.len() > 400 || !path.to_ascii_lowercase().ends_with(".md") ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) ||
            destination.trim().is_empty() || destination.len() > 400 {
            return Err("Markdown import request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/markdown", Some(json!({
            "path": path, "source_sha256": source_sha256, "destination": destination
        })))
    }
}

blocking_backend_command! {
    backend_brain_import_conversation(path: String, conversation_id: String, source_sha256: String, destination: String, reviewed_sha256: String) state {
        if path.trim().is_empty() || path.len() > 400 || conversation_id.trim().is_empty() || conversation_id.len() > 220 ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) ||
            destination.trim().is_empty() || destination.len() > 400 ||
            reviewed_sha256.len() != 64 || !reviewed_sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return Err("conversation import request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256,
            "destination": destination, "reviewed_sha256": reviewed_sha256
        })))
    }
}

blocking_backend_command! {
    backend_goal_check_retry(request_body: Value) state {
        if !request_body.is_object() || request_body.to_string().len() > 4096 {
            return Err("goal corrective retry request is invalid".into());
        }
        request(&state, "POST", "/v1/goal-check-retry", Some(request_body))
    }
}

blocking_backend_command! {
    backend_goal_dependency_impact(request_body: Value) state {
        let valid = request_body.as_object().is_some_and(|body| {
            body.get("action").and_then(Value::as_str).is_some_and(|action| matches!(action, "inspect" | "preview" | "save"))
                && ["goal_id", "step_id", "job_id"].iter().all(|key| body.get(*key).and_then(Value::as_str)
                    .is_some_and(|id| id.len() == 36 && id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')))
                && body.get("step_index").and_then(Value::as_u64).is_some_and(|index| index < 10)
        });
        if !valid || request_body.to_string().len() > 16000 { return Err("goal dependency review is invalid".into()); }
        request(&state, "POST", "/v1/goal-dependency-impact", Some(request_body))
    }
}

blocking_backend_command! {
    backend_goal_recovery_inspection(request_body: Value) state {
        let valid = request_body.as_object().is_some_and(|body| {
            body.get("action").and_then(Value::as_str).is_some_and(|action| matches!(action, "list" | "page"))
                && body.get("goal_id").and_then(Value::as_str)
                    .is_some_and(|id| id.len() == 36 && id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-'))
                && body.get("proposal_sha256").and_then(Value::as_str)
                    .is_some_and(|hash| hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit()))
        });
        if !valid || request_body.to_string().len() > 2048 { return Err("goal recovery inspection is invalid".into()); }
        request(&state, "POST", "/v1/goal-recovery-inspection", Some(request_body))
    }
}

blocking_backend_command! {
    backend_goal_evidence_repair(request_body: Value) state {
        let valid = request_body.as_object().is_some_and(|body| {
            body.get("action").and_then(Value::as_str).is_some_and(|action| matches!(action, "preview" | "save"))
                && ["goal_id", "step_id", "job_id"].iter().all(|key| body.get(*key).and_then(Value::as_str)
                    .is_some_and(|id| id.len() == 36 && id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')))
                && body.get("step_index").and_then(Value::as_u64).is_some_and(|index| index < 10)
                && body.get("result_sha256").and_then(Value::as_str).is_some_and(|hash| hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit()))
                && body.get("excerpt").and_then(Value::as_str).is_some_and(|text| (1..=500).contains(&text.chars().count()))
                && body.get("evidence").and_then(Value::as_str).is_some_and(|text| (20..=2000).contains(&text.trim().chars().count()))
        });
        if !valid || request_body.to_string().len() > 16000 { return Err("goal evidence review is invalid".into()); }
        request(&state, "POST", "/v1/goal-evidence-repair", Some(request_body))
    }
}

blocking_backend_command! {
    backend_proactive_assistance(request_body: Value) state {
        let valid = request_body.as_object().is_some_and(|body| {
            match body.get("action").and_then(Value::as_str) {
                Some("list" | "dismissed" | "workflow_list" | "workflow_dismissed") => body.len() == 1 ||
                    (body.len() == 2 && body.get("before").is_some_and(|value| value.is_null() ||
                        value.as_u64().is_some_and(|id| (1..=9_007_199_254_740_991).contains(&id)))),
                Some("consent" | "restart_consent" | "rejection_consent" | "workflow_consent") =>
                    body.len() == 2 && body.get("enabled").and_then(Value::as_bool).is_some(),
                Some("review" | "dismiss" | "restore" | "workflow_review" | "workflow_dismiss" | "workflow_restore") =>
                    body.len() == 2 && body.get("event_id").and_then(Value::as_u64)
                    .is_some_and(|id| (1..=9_007_199_254_740_991).contains(&id)),
                _ => false,
            }
        });
        if !valid { return Err("local assistance request is invalid".into()); }
        request(&state, "POST", "/v1/proactive-assistance", Some(request_body))
    }
}

blocking_backend_command! {
    backend_goal_dispatch_window(request_body: Value) state {
        let valid = request_body.as_object().is_some_and(|body| {
            body.get("action").and_then(Value::as_str).is_some_and(|action| matches!(action, "preview" | "save"))
                && body.get("goal_id").and_then(Value::as_str).is_some_and(|id| id.len() == 36 && id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-'))
                && body.get("seconds").is_some_and(|seconds| seconds.is_null() || seconds.as_u64().is_some_and(|n| (60..=86400).contains(&n)))
        });
        if !valid || request_body.to_string().len() > 2048 { return Err("goal dispatch window request is invalid".into()); }
        request(&state, "POST", "/v1/goal-dispatch-window", Some(request_body))
    }
}

blocking_backend_command! {
    backend_goal_window_renewal(request_body: Value) state {
        if !request_body.as_object().is_some_and(|body| {
            body.get("action").and_then(Value::as_str).is_some_and(|action| matches!(action, "preview" | "save"))
                && body.get("goal_id").and_then(Value::as_str).is_some_and(|id| id.len() == 36 && id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-'))
                && body.get("seconds").and_then(Value::as_u64).is_some_and(|n| (60..=86400).contains(&n))
                && body.get("reason").and_then(Value::as_str).is_some_and(|reason| (20..=500).contains(&reason.trim().chars().count()))
        }) || request_body.to_string().len() > 4000 {
            return Err("goal window renewal is invalid".into());
        }
        request(&state, "POST", "/v1/goal-window-renewal", Some(request_body))
    }
}

blocking_backend_command! {
    backend_goal_allowance_review(request_body: Value) state {
        if !request_body.as_object().is_some_and(|body| {
            body.get("action").and_then(Value::as_str).is_some_and(|action| matches!(action, "preview" | "save"))
                && body.get("goal_id").and_then(Value::as_str).is_some_and(|id| id.len() == 36 && id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-'))
                && body.get("request_limit").and_then(Value::as_u64).is_some_and(|n| (1..=100).contains(&n))
                && body.get("token_limit").and_then(Value::as_u64).is_some_and(|n| (100..=10_000_000).contains(&n))
                && body.get("reason").and_then(Value::as_str).is_some_and(|reason| (20..=500).contains(&reason.trim().chars().count()))
        }) || request_body.to_string().len() > 4000 {
            return Err("goal allowance review is invalid".into());
        }
        request(&state, "POST", "/v1/goal-allowance-review", Some(request_body))
    }
}

blocking_backend_command! {
    backend_custom_instructions(request_body: Value) state {
        if !request_body.as_object().is_some_and(|body| {
            body.get("action").and_then(Value::as_str).is_some_and(|action| matches!(action, "resolve" | "history" | "preview" | "save"))
                && body.get("scope").and_then(Value::as_array).is_some_and(|scope| scope.len() <= 5 && scope.iter().all(|part|
                    part.as_str().is_some_and(|value| !value.is_empty() && value.len() <= 80)))
        }) || request_body.to_string().len() > 16_000 {
            return Err("custom instruction request is invalid".into());
        }
        request(&state, "POST", "/v1/custom-instructions", Some(request_body))
    }
}

blocking_backend_command! {
    backend_brain_import_multi_window(path: String, conversation_id: String, source_sha256: String,
        pages: Vec<Value>, note_sha256: String, destination: String) state {
        let valid_hash = |hash: &str| hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        let valid_page = |page: &Value| page.as_object().is_some_and(|fields| fields.len() == 2
            && fields.get("offset").and_then(Value::as_u64).is_some_and(|v| v <= 100_000 && v % 4 == 0)
            && fields.get("passages").and_then(Value::as_array).is_some_and(|parts| !parts.is_empty() && parts.len() <= 4
                && parts.iter().all(|p| p.as_object().is_some_and(|f| f.len() == 3
                    && f.get("index").and_then(Value::as_u64).is_some_and(|v| v < 4)
                    && f.get("start").and_then(Value::as_u64).is_some_and(|v| v <= 40_000)
                    && f.get("end").and_then(Value::as_u64).is_some_and(|v| v <= 40_000)))));
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip"))
            || conversation_id.trim().is_empty() || conversation_id.len() > 220 || !valid_hash(&source_sha256)
            || !valid_hash(&note_sha256) || destination.trim().is_empty() || destination.len() > 400
            || !(2..=3).contains(&pages.len()) || !pages.iter().all(valid_page) {
            return Err("combined message import request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/multi-window", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256,
            "pages": pages, "note_sha256": note_sha256, "destination": destination
        })))
    }
}

blocking_backend_command! {
    backend_brain_import_message_fragment(path: String, conversation_id: String, source_sha256: String,
        index: u32, offset: u32, start: u32, end: u32, note_sha256: String, destination: String) state {
        let valid_hash = |hash: &str| hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip"))
            || conversation_id.trim().is_empty() || conversation_id.len() > 220 || !valid_hash(&source_sha256)
            || !valid_hash(&note_sha256) || index >= 100_000 || offset > 25_000_000 || !offset.is_multiple_of(8000)
            || end <= start || end > 16_000 || end - start > 8000 || destination.trim().is_empty() || destination.len() > 400 {
            return Err("visible message import request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/message-fragment", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256, "index": index,
            "offset": offset, "start": start, "end": end, "note_sha256": note_sha256, "destination": destination
        })))
    }
}

blocking_backend_command! {
    backend_brain_import_message_window(path: String, conversation_id: String, source_sha256: String,
        offset: u32, passages: Vec<Value>, note_sha256: String, destination: String) state {
        let valid_hash = |hash: &str| hash.len() == 64 && hash.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip"))
            || conversation_id.trim().is_empty() || conversation_id.len() > 220 || !valid_hash(&source_sha256)
            || !valid_hash(&note_sha256) || offset > 100_000 || !offset.is_multiple_of(4)
            || destination.trim().is_empty() || destination.len() > 400 || passages.is_empty() || passages.len() > 4
            || !passages.iter().all(|p| p.as_object().is_some_and(|fields| fields.len() == 3
                && fields.get("index").and_then(Value::as_u64).is_some_and(|v| v < 4)
                && fields.get("start").and_then(Value::as_u64).is_some_and(|v| v <= 40_000)
                && fields.get("end").and_then(Value::as_u64).is_some_and(|v| v <= 40_000))) {
            return Err("visible message import request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/message-window", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256,
            "offset": offset, "passages": passages, "note_sha256": note_sha256, "destination": destination
        })))
    }
}

blocking_backend_command! {
    backend_brain_import_conversation_excerpt(
        path: String, conversation_id: String, source_sha256: String, start: u32, end: u32,
        note_sha256: String, destination: String, ranges: Option<Vec<Value>>,
    ) state {
        if path.trim().is_empty() || path.len() > 400 || conversation_id.trim().is_empty() || conversation_id.len() > 220
            || source_sha256.len() != 64 || !source_sha256.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
            || note_sha256.len() != 64 || !note_sha256.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
            || end <= start || end - start > 8_000 || end > 500_000 || destination.trim().is_empty() || destination.len() > 400
            || ranges.as_ref().is_some_and(|items| items.len() < 2 || items.len() > 10 || !items.iter().all(|item|
                item.as_object().is_some_and(|fields| fields.len() == 2 && fields.get("start").and_then(Value::as_u64).is_some_and(|v| v <= 500_000)
                    && fields.get("end").and_then(Value::as_u64).is_some_and(|v| v <= 500_000))))
        {
            return Err("conversation excerpt import request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/excerpt", Some(json!({
            "path": path, "conversation_id": conversation_id, "source_sha256": source_sha256,
            "start": start, "end": end, "note_sha256": note_sha256, "destination": destination, "ranges": ranges
        })))
    }
}

blocking_backend_command! {
    backend_brain_import_conversation_batch(path: String, source_sha256: String, selections: Vec<Value>) state {
        if path.trim().is_empty() || path.len() > 400 || !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("json" | "zip")) ||
            source_sha256.len() != 64 || !source_sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) ||
            selections.is_empty() || selections.len() > 10 || !selections.iter().all(|item| item.as_object().is_some_and(|fields| {
                fields.len() == 3 && fields.get("conversation_id").and_then(Value::as_str).is_some_and(|value| !value.trim().is_empty() && value.len() <= 220) &&
                fields.get("destination").and_then(Value::as_str).is_some_and(|value| !value.trim().is_empty() && value.len() <= 400) &&
                fields.get("reviewed_sha256").and_then(Value::as_str).is_some_and(|value| value.len() == 64 && value.bytes().all(|byte| byte.is_ascii_hexdigit()))
            })) {
            return Err("conversation batch import request is invalid".into());
        }
        request(&state, "POST", "/v1/brain/import/conversations/batch", Some(json!({
            "path": path, "source_sha256": source_sha256, "selections": selections
        })))
    }
}

blocking_backend_command! {
    backend_tasks() state {
        request(&state, "GET", "/v1/tasks", None)
    }
}

blocking_backend_command! {
    backend_task_detail(task_id: String) state {
        if task_id.len() != 36 || !task_id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') {
            return Err("task identifier is invalid".into());
        }
        request(&state, "GET", &format!("/v1/tasks/{task_id}"), None)
    }
}

blocking_backend_command! {
    backend_brain_memory_item(key: String) state {
        if key.trim().is_empty() || key.len() > 200 { return Err("memory key is invalid".into()); }
        request(&state, "GET", &format!("/v1/memory/item?key={}", encode_query(&key)), None)
    }
}

blocking_backend_command! {
    backend_learning() state {
        request(&state, "GET", "/v1/learning", None)
    }
}

blocking_backend_command! {
    backend_learning_evaluate(task_id: String, rating: u8, feedback: String, instruction_proposal: String) state {
        if task_id.is_empty() || task_id.len() > 100 || !(1..=5).contains(&rating) || feedback.len() > 1500 || instruction_proposal.len() > 1500 {
            return Err("learning evaluation is invalid".into());
        }
        request(&state, "POST", "/v1/learning/evaluate", Some(json!({"task_id": task_id, "rating": rating, "feedback": feedback, "instruction_proposal": instruction_proposal})))
    }
}

blocking_backend_command! {
    backend_learning_decide(id: String, state: String) backend {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') || !matches!(state.as_str(), "approved" | "rejected" | "deleted") {
            return Err("learning decision is invalid".into());
        }
        request(&backend, "POST", &format!("/v1/learning/{id}"), Some(json!({"state": state})))
    }
}

blocking_backend_command! {
    backend_learning_correct_rating(id: String, rating: u8, expected_updated: f64, reason: String) backend {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-')
            || !(1..=5).contains(&rating) || !expected_updated.is_finite() || expected_updated <= 0.0
            || !matches!(reason.as_str(), "entry_error" | "new_evidence" | "criterion_misread") {
            return Err("learning rating correction is invalid".into());
        }
        request(&backend, "POST", &format!("/v1/learning/{id}"),
                Some(json!({"rating": rating, "expected_updated": expected_updated, "reason": reason})))
    }
}

blocking_backend_command! {
    backend_security_workspace(action: String, assessment_id: Option<String>, finding_id: Option<String>, payload: Option<Value>) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        let (method, path, body) = match action.as_str() {
            "list" if assessment_id.is_none() && finding_id.is_none() && payload.is_none() => ("GET", "/v1/security/assessments".to_owned(), None),
            "create" if assessment_id.is_none() && finding_id.is_none() && payload.is_some() => ("POST", "/v1/security/assessments".to_owned(), payload),
            "get" | "report" | "remediation_worklist" | "closure_review" | "scope_coverage" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_none() => {
                let suffix = match action.as_str() { "report" => "/report", "remediation_worklist" => "/remediation-worklist", "closure_review" => "/closure-review", "scope_coverage" => "/scope-coverage", _ => "" };
                ("GET", format!("/v1/security/assessments/{}{suffix}", assessment_id.as_deref().unwrap_or_default()), None)
            }
            "assessment_timeline" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none()
                && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields|
                    fields.len() == 2 && fields.contains_key("before") && fields.get("expected_updated").and_then(Value::as_f64).is_some()))
                => ("POST", format!("/v1/security/assessments/{}/timeline", assessment_id.as_deref().unwrap_or_default()), payload),
            "report_history" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none()
                && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields|
                    fields.len() == 4 && fields.get("expected_updated").and_then(Value::as_f64).is_some_and(|v| v > 0.0)
                    && fields.get("target").and_then(Value::as_str).is_some_and(|v| !v.is_empty() && v.len() <= 400)
                    && ["baseline_id", "current_id"].iter().all(|key| fields.get(*key).is_some_and(|v|
                        v.is_null() || v.as_u64().is_some_and(|id| id > 0 && id < (1u64 << 53)))))) =>
                ("POST", format!("/v1/security/assessments/{}/report-history", assessment_id.as_deref().unwrap_or_default()), payload),
            "transition" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/state", assessment_id.as_deref().unwrap_or_default()), payload),
            "renew_authorization" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/authorization-renewal", assessment_id.as_deref().unwrap_or_default()), payload),
            "authorise_draft" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/draft-authorization", assessment_id.as_deref().unwrap_or_default()), payload),
            "draft_scope_copy" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/draft-scope-copy", assessment_id.as_deref().unwrap_or_default()), payload),
            "carry_forward_finding" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/findings/carry-forward", assessment_id.as_deref().unwrap_or_default()), payload),
            "add_finding" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/findings", assessment_id.as_deref().unwrap_or_default()), payload),
            "source_review" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/source-review", assessment_id.as_deref().unwrap_or_default()), payload),
            "dependency_review" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/dependency-review", assessment_id.as_deref().unwrap_or_default()), payload),
            "review_compare" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none()
                && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields|
                    fields.len() == 2
                    && fields.get("path").and_then(Value::as_str).is_some_and(|path| !path.trim().is_empty() && path.len() <= 400)
                    && fields.get("kind").and_then(Value::as_str).is_some_and(|kind| matches!(kind, "source" | "secret"))))
                => ("POST", format!("/v1/security/assessments/{}/review-compare", assessment_id.as_deref().unwrap_or_default()), payload),
            "review_compare_workspace" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none()
                && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields|
                    fields.len() == 2
                    && fields.get("directory").and_then(Value::as_str).is_some_and(|path| !path.trim().is_empty() && path.len() <= 360)
                    && fields.get("kind").and_then(Value::as_str).is_some_and(|kind| matches!(kind, "source" | "secret"))))
                => ("POST", format!("/v1/security/assessments/{}/review-compare-workspace", assessment_id.as_deref().unwrap_or_default()), payload),
            "secret_review" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 1 && fields.get("path").and_then(Value::as_str).is_some_and(|path| !path.trim().is_empty() && path.len() <= 400))) => ("POST", format!("/v1/security/assessments/{}/secret-review", assessment_id.as_deref().unwrap_or_default()), payload),
            "secret_review_workspace" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 1 && fields.get("directory").and_then(Value::as_str).is_some_and(|path| !path.trim().is_empty() && path.len() <= 360))) => ("POST", format!("/v1/security/assessments/{}/secret-review-workspace", assessment_id.as_deref().unwrap_or_default()), payload),
            "source_review_workspace"
                if assessment_id.as_deref().is_some_and(valid_id)
                    && finding_id.is_none()
                    && payload.is_some() =>
            {
                (
                    "POST",
                    format!(
                        "/v1/security/assessments/{}/source-review-workspace",
                        assessment_id.as_deref().unwrap_or_default()
                    ),
                    payload,
                )
            }
            "sarif_preview" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/sarif-preview", assessment_id.as_deref().unwrap_or_default()), payload),
            "bandit_preview" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/bandit-preview", assessment_id.as_deref().unwrap_or_default()), payload),
            "bandit_import" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/bandit-import", assessment_id.as_deref().unwrap_or_default()), payload),
            "bandit_compare" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/bandit-compare", assessment_id.as_deref().unwrap_or_default()), payload),
            "sarif_compare" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/sarif-compare", assessment_id.as_deref().unwrap_or_default()), payload),
            "sarif_import" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/sarif-import", assessment_id.as_deref().unwrap_or_default()), payload),
            "passive_http_review" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.is_none() && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/passive-http-review", assessment_id.as_deref().unwrap_or_default()), payload),
            "finding_retest_inspection" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id) && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 2 && fields.get("expected_updated").and_then(Value::as_f64).is_some() && fields.get("event_id").and_then(Value::as_u64).is_some_and(|id| id > 0 && id < (1u64 << 53)))) => ("POST", format!("/v1/security/assessments/{}/findings/{}/retest-inspection", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_risk_inspection" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id) && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 2 && fields.get("expected_updated").and_then(Value::as_f64).is_some_and(|value| value > 0.0) && fields.get("event_id").and_then(Value::as_u64).is_some_and(|id| id > 0 && id < (1u64 << 53)))) => ("POST", format!("/v1/security/assessments/{}/findings/{}/risk-inspection", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_plan_inspection" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id) && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 2 && fields.get("expected_updated").and_then(Value::as_f64).is_some_and(|value| value > 0.0) && fields.get("event_id").and_then(Value::as_u64).is_some_and(|id| id > 0 && id < (1u64 << 53)))) => ("POST", format!("/v1/security/assessments/{}/findings/{}/plan-inspection", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_lineage" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id)
                && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 1
                    && fields.get("expected_updated").and_then(Value::as_f64).is_some_and(|value| value > 0.0))) =>
                ("POST", format!("/v1/security/assessments/{}/findings/{}/lineage", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_history" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id)
                && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 2
                    && fields.get("expected_updated").and_then(Value::as_f64).is_some_and(|value| value > 0.0)
                    && fields.get("before").is_some_and(|value| value.is_null() || value.as_u64().is_some_and(|id| id > 0 && id < (1u64 << 53))))) =>
                ("POST", format!("/v1/security/assessments/{}/findings/{}/history", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_correction" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id)
                && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields|
                    fields.len() == 7 && fields.get("owner_acknowledged").and_then(Value::as_bool) == Some(true)
                    && ["expected_updated", "expected_assessment_updated"].iter().all(|key| fields.get(*key).and_then(Value::as_f64).is_some_and(|value| value > 0.0))
                    && ["title", "severity", "summary", "recommendation"].iter().all(|key| fields.get(*key).and_then(Value::as_str).is_some())))
                => ("POST", format!("/v1/security/assessments/{}/findings/{}/correction", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_transition" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id) && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/findings/{}/state", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_remediation" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id) && payload.is_some() => ("POST", format!("/v1/security/assessments/{}/findings/{}/remediation", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_retest" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id) && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 7 && fields.get("expected_updated").and_then(Value::as_f64).is_some() && fields.get("expected_plan_updated").and_then(Value::as_f64).is_some() && matches!(fields.get("outcome").and_then(Value::as_str), Some("fail" | "inconclusive")) && fields.get("owner_acknowledged").and_then(Value::as_bool) == Some(true) && ["method", "reference", "observation"].iter().all(|key| fields.get(*key).and_then(Value::as_str).is_some()))) => ("POST", format!("/v1/security/assessments/{}/findings/{}/retest", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_risk_acceptance" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id) && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 3 && fields.get("rationale").and_then(Value::as_str).is_some_and(|value| (20..=500).contains(&value.chars().count())) && fields.get("review_due_date").and_then(Value::as_str).is_some_and(|value| value.len() == 10) && fields.get("expected_updated").and_then(Value::as_f64).is_some())) => ("POST", format!("/v1/security/assessments/{}/findings/{}/risk-acceptance", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            "finding_risk_review" if assessment_id.as_deref().is_some_and(valid_id) && finding_id.as_deref().is_some_and(valid_id) && payload.as_ref().is_some_and(|body| body.as_object().is_some_and(|fields| fields.len() == 4 && fields.get("rationale").and_then(Value::as_str).is_some_and(|value| (20..=500).contains(&value.chars().count())) && fields.get("review_due_date").and_then(Value::as_str).is_some_and(|value| value.len() == 10) && fields.get("expected_updated").and_then(Value::as_f64).is_some() && fields.get("owner_acknowledged").and_then(Value::as_bool) == Some(true))) => ("POST", format!("/v1/security/assessments/{}/findings/{}/risk-review", assessment_id.as_deref().unwrap_or_default(), finding_id.as_deref().unwrap_or_default()), payload),
            _ => return Err("security workspace request is invalid".into()),
        };
        request(&state, method, &path, body)
    }
}

blocking_backend_command! {
    backend_schedules() state {
        request(&state, "GET", "/v1/schedules", None)
    }
}

blocking_backend_command! {
    backend_schedule_action(id: String, action: String) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid schedule identifier".into()); }
        if !matches!(action.as_str(), "pause" | "resume" | "delete") { return Err("invalid schedule action".into()); }
        request(&state, "POST", &format!("/v1/schedules/{id}"), Some(json!({"action": action})))
    }
}

blocking_backend_command! {
    backend_swarm_start(tasks: Vec<Value>, request_limit: u32, token_limit: u32, shared_context: String, external_allowed: bool, workforce_binding: Option<Value>) state {
        let binding = workforce_binding.unwrap_or(Value::Null);
        request(&state, "POST", "/v1/swarms", Some(json!({"tasks": tasks, "request_limit": request_limit, "token_limit": token_limit, "shared_context": shared_context, "external_allowed": external_allowed, "workforce_id": binding.get("id"), "workforce_revision": binding.get("revision"), "knowledge": binding.get("knowledge")})))
    }
}

blocking_backend_command! {
    backend_swarm_status(id: String) state {
        if id.is_empty() || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') { return Err("invalid swarm identifier".into()); }
        request(&state, "GET", &format!("/v1/swarms/{id}"), None)
    }
}

blocking_backend_command! {
    backend_workforce() state request(&state, "GET", "/v1/workforce", None)
}

blocking_backend_command! {
    backend_workforce_learning() state request(&state, "GET", "/v1/workforce/learning", None)
}

blocking_backend_command! {
    backend_workforce_skill_candidate(workforce_id: String, agent_id: String, revision: String) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        if !valid_id(&workforce_id) || !valid_id(&agent_id) || revision.len() != 64 || !revision.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return Err("saved specialist identity or revision is invalid".into());
        }
        request(&state, "POST", "/v1/workforce/skill-draft", Some(json!({"workforce_id": workforce_id, "agent_id": agent_id, "revision": revision})))
    }
}

blocking_backend_command! {
    backend_workforce_learning_analyze() state request(&state, "POST", "/v1/workforce/learning/proposals/analyze", Some(json!({})))
}

blocking_backend_command! {
    backend_workforce_proposal_decide(id: String, decision: String, expected_evidence_sha256: Option<String>, reason_category: Option<String>) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid improvement proposal identifier".into()); }
        if !matches!(decision.as_str(), "approved" | "rejected" | "refresh" | "withdraw") { return Err("invalid improvement proposal decision".into()); }
        let digest = expected_evidence_sha256.ok_or("improvement evidence digest is required")?;
        if digest.len() != 64 || !digest.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)) { return Err("improvement evidence digest is invalid".into()); }
        if decision == "rejected" && !matches!(reason_category.as_deref(), Some("unsafe_instruction" | "insufficient_evidence" | "wrong_role" | "not_useful")) {
            return Err("a fixed improvement rejection reason is required".into());
        }
        if decision != "rejected" && reason_category.is_some() { return Err("rejection reason is invalid for this decision".into()); }
        let body = if decision == "rejected" {
            json!({"decision": decision, "expected_evidence_sha256": digest, "reason_category": reason_category})
        } else { json!({"decision": decision, "expected_evidence_sha256": digest}) };
        request(&state, "POST", &format!("/v1/workforce/learning/proposals/{id}"), Some(body))
    }
}

blocking_backend_command! {
    backend_workforce_proposal_history(id: String, before: Option<u64>) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
            return Err("invalid improvement proposal identifier".into());
        }
        if before.is_some_and(|value| value == 0 || value > i64::MAX as u64) { return Err("invalid improvement history cursor".into()); }
        let suffix = before.map(|value| format!("?before={value}")).unwrap_or_default();
        request(&state, "GET", &format!("/v1/workforce/learning/proposals/{id}/history{suffix}"), None)
    }
}

blocking_backend_command! {
    backend_workforce_trial(id: String, body: Value) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
            return Err("invalid improvement proposal identifier".into());
        }
        if !body.is_object() { return Err("invalid trial request".into()); }
        request(&state, "POST", &format!("/v1/workforce/learning/proposals/{id}/trial"), Some(body))
    }
}

blocking_backend_command! {
    backend_workforce_proposal_comparison(id: String) state {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') {
            return Err("invalid improvement proposal identifier".into());
        }
        request(&state, "GET", &format!("/v1/workforce/learning/proposals/{id}/comparison"), None)
    }
}

blocking_backend_command! {
    backend_workforce_restored_decision(id: String, decision: Option<String>, reason: Option<String>,
        snapshot_sha256: Option<String>, confirmed: Option<bool>, before_id: Option<u64>) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
            return Err("invalid rollback monitoring identifier".into());
        }
        let path = format!("/v1/workforce/learning/proposals/{id}/restored-decision");
        if decision.is_none() && reason.is_none() && snapshot_sha256.is_none() && confirmed.is_none() {
            if let Some(before) = before_id {
                if !(1..=9_007_199_254_740_991).contains(&before) { return Err("invalid rollback history cursor".into()); }
                return request(&state, "GET", &format!("{path}?before={before}"), None);
            }
            return request(&state, "GET", &path, None);
        }
        if before_id.is_some() { return Err("invalid rollback history cursor".into()); }
        let decision = decision.ok_or("rollback decision is required")?;
        let reason = reason.ok_or("rollback reason is required")?;
        let digest = snapshot_sha256.ok_or("rollback snapshot is required")?;
        if !matches!((decision.as_str(), reason.as_str()),
            ("continue_observation", "monitor_more" | "acceptable_tradeoff") |
            ("close_followup", "acceptable_outcome") |
            ("request_fresh_review", "quality_concern" | "reliability_concern" | "resource_concern"))
            || digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
            || confirmed != Some(true) {
            return Err("invalid rollback monitoring decision".into());
        }
        request(&state, "POST", &path, Some(json!({"decision": decision, "reason": reason,
            "snapshot_sha256": digest, "confirmed": true})))
    }
}

blocking_backend_command! {
    backend_workforce_monitor_rebaseline(id: String, review_sha256: Option<String>, confirmed: Option<bool>) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
            return Err("invalid monitoring proposal identifier".into());
        }
        let path = format!("/v1/workforce/learning/proposals/{id}/monitor-rebaseline");
        if review_sha256.is_none() && confirmed.is_none() {
            return request(&state, "GET", &path, None);
        }
        let digest = review_sha256.ok_or("monitoring review is required")?;
        if digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
            || confirmed != Some(true) { return Err("invalid monitoring rebaseline".into()); }
        request(&state, "POST", &path, Some(json!({"review_sha256": digest, "confirmed": true})))
    }
}

blocking_backend_command! {
    backend_workforce_monitor_decision(id: String, decision: Option<String>, reason: Option<String>,
        snapshot_sha256: Option<String>, confirmed: Option<bool>, before_id: Option<u64>) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
            return Err("invalid monitoring proposal identifier".into());
        }
        let path = format!("/v1/workforce/learning/proposals/{id}/monitor-decision");
        if decision.is_none() && reason.is_none() && snapshot_sha256.is_none() && confirmed.is_none() {
            if let Some(before) = before_id {
                if !(1..=9_007_199_254_740_991).contains(&before) { return Err("invalid monitoring history cursor".into()); }
                return request(&state, "GET", &format!("{path}?before={before}"), None);
            }
            return request(&state, "GET", &path, None);
        }
        if before_id.is_some() { return Err("invalid monitoring history cursor".into()); }
        let decision = decision.ok_or("monitoring decision is required")?;
        let reason = reason.ok_or("monitoring reason is required")?;
        let digest = snapshot_sha256.ok_or("monitoring snapshot is required")?;
        if !matches!((decision.as_str(), reason.as_str()),
            ("continue_observation", "insufficient_evidence" | "acceptable_tradeoff") |
            ("request_rollback_review", "quality_concern" | "reliability_concern" | "resource_concern"))
            || digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
            || confirmed != Some(true) {
            return Err("invalid monitoring decision".into());
        }
        request(&state, "POST", &path, Some(json!({"decision": decision, "reason": reason,
            "snapshot_sha256": digest, "confirmed": true})))
    }
}

blocking_backend_command! {
    backend_workforce_reconsider(id: String, review_sha256: Option<String>, confirmed: Option<bool>) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
            return Err("invalid proposal identifier".into());
        }
        let path = format!("/v1/workforce/learning/proposals/{id}/reconsider");
        if review_sha256.is_none() && confirmed.is_none() {
            return request(&state, "GET", &path, None);
        }
        let digest = review_sha256.ok_or("reconsideration review is required")?;
        if confirmed != Some(true) || digest.len() != 64 ||
            !digest.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
            return Err("invalid reconsideration confirmation".into());
        }
        request(&state, "POST", &path, Some(json!({"review_sha256": digest, "confirmed": true})))
    }
}

blocking_backend_command! {
    backend_workforce_matched_page(id: String, comparison: String, offset: u32, sha256: String) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')
            || !matches!(comparison.as_str(), "candidate" | "applied" | "restored") || offset >= 100
            || !offset.is_multiple_of(10) || sha256.len() != 64
            || !sha256.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
            return Err("invalid matched evidence page".into());
        }
        request(&state, "GET", &format!("/v1/workforce/learning/proposals/{id}/matched-page?comparison={comparison}&offset={offset}&sha256={sha256}"), None)
    }
}

blocking_backend_command! {
    backend_workforce_outcome_page(id: String, cohort: String, offset: u32, sha256: String) state {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-')
            || !matches!(cohort.as_str(), "baseline" | "follow_up") || offset >= 500 || !offset.is_multiple_of(20)
            || sha256.len() != 64 || !sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return Err("invalid outcome review page".into());
        }
        request(&state, "GET", &format!("/v1/workforce/learning/proposals/{id}/outcome-page?cohort={cohort}&offset={offset}&sha256={sha256}"), None)
    }
}

blocking_backend_command! {
    backend_workforce_reconsideration_inbox(before: Option<String>) state {
        if before.as_ref().is_some_and(|value| value.len() != 36 ||
            !value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-')) {
            return Err("invalid reconsideration inbox cursor".into());
        }
        let suffix = before.map(|value| format!("?before={value}")).unwrap_or_default();
        request(&state, "GET", &format!("/v1/workforce/learning/proposals/rejected-inbox{suffix}"), None)
    }
}

blocking_backend_command! {
    backend_workforce_proposal_inbox(before: Option<String>) state {
        if before.as_ref().is_some_and(|value| value.len() != 36 ||
            !value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-')) {
            return Err("invalid improvement inbox cursor".into());
        }
        let suffix = before.map(|value| format!("?before={value}")).unwrap_or_default();
        request(&state, "GET", &format!("/v1/workforce/learning/proposals/inbox{suffix}"), None)
    }
}

blocking_backend_command! {
    backend_goals() state request(&state, "GET", "/v1/goals", None)
}

blocking_backend_command! {
    backend_goals_page(after: String) state {
        if after.is_empty() || after.len() > 200 || !after.bytes().all(|byte|
            byte.is_ascii_alphanumeric() || byte == b'-' || byte == b'_') {
            return Err("invalid goal page cursor".into());
        }
        request(&state, "GET", &format!("/v1/goals/page?after={after}"), None)
    }
}

blocking_backend_command! {
    backend_goal_evidence_bindings(id: String) state {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') { return Err("invalid goal identifier".into()); }
        request(&state, "GET", &format!("/v1/goals/{id}/evidence-bindings"), None)
    }
}

blocking_backend_command! {
    backend_goal_replan_suggestion(id: String, step_index: u32) state {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') || step_index > 9 {
            return Err("invalid goal milestone".into());
        }
        request(&state, "GET", &format!("/v1/goals/{id}/replan-suggestion?step={step_index}"), None)
    }
}

blocking_backend_command! {
    backend_goal_result_review(id: String, step_id: String, job_id: String, offset: u64, expected_sha256: Option<String>) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        if !valid_id(&id) || !valid_id(&step_id) || !valid_id(&job_id) ||
            expected_sha256.as_ref().is_some_and(|digest| digest.len() != 64 || !digest.bytes().all(|byte| byte.is_ascii_hexdigit())) ||
            (offset > 0 && expected_sha256.is_none()) {
            return Err("invalid goal result review".into());
        }
        request(&state, "POST", &format!("/v1/goals/{id}/result-review"), Some(json!({
            "step_id": step_id, "job_id": job_id, "offset": offset, "expected_sha256": expected_sha256
        })))
    }
}

blocking_backend_command! {
    backend_goal_result_check(id: String, step_id: String, job_id: String, expected_sha256: String, pointer: String, expected_json: String) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        if !valid_id(&id) || !valid_id(&step_id) || !valid_id(&job_id) ||
            expected_sha256.len() != 64 || !expected_sha256.bytes().all(|byte| byte.is_ascii_hexdigit()) ||
            pointer.len() > 1200 || expected_json.is_empty() || expected_json.len() > 4000 {
            return Err("invalid goal result check".into());
        }
        request(&state, "POST", &format!("/v1/goals/{id}/result-check"), Some(json!({
            "step_id": step_id, "job_id": job_id, "expected_sha256": expected_sha256,
            "pointer": pointer, "expected_json": expected_json
        })))
    }
}

blocking_backend_command! {
    backend_goal_execution_preview(id: String, handoff_sha256: Option<String>) state {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') { return Err("invalid goal identifier".into()); }
        let query = if let Some(digest) = handoff_sha256 {
            if digest.len() != 64 || !digest.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)) {
                return Err("invalid handoff fingerprint".into());
            }
            format!("?handoff_sha256={digest}")
        } else { String::new() };
        request(&state, "GET", &format!("/v1/goals/{id}/execution-preview{query}"), None)
    }
}

blocking_backend_command! {
    backend_goal_history_page(id: String, before: u64) state {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') || before == 0 || before > i64::MAX as u64 { return Err("invalid goal history request".into()); }
        request(&state, "GET", &format!("/v1/goals/{id}/history?before={before}"), None)
    }
}

blocking_backend_command! {
    backend_goal_future_milestone(id: String, expected_current_step: u32, expected_step_ids: Vec<String>, target_step_id: String, owner_note: Option<String>, restore: bool) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        if !valid_id(&id) || !valid_id(&target_step_id) || expected_current_step >= 10
            || !(1..=10).contains(&expected_step_ids.len()) || expected_step_ids.iter().any(|value| !valid_id(value))
            || (restore && owner_note.is_some())
            || (!restore && !owner_note.as_ref().is_some_and(|note| (20..=500).contains(&note.trim().chars().count()))) {
            return Err("goal future milestone review is invalid".into());
        }
        let mut body = json!({"action": if restore { "restore_future" } else { "remove_future" },
            "expected_current_step": expected_current_step, "expected_step_ids": expected_step_ids, "target_step_id": target_step_id});
        if !restore { body["owner_note"] = json!(owner_note); }
        request(&state, "POST", &format!("/v1/goals/{id}"), Some(body))
    }
}

blocking_backend_command! {
    backend_goal_configure_json_check(id: String, step_index: u32, step_id: String, criterion_id: String, pointer: Option<String>, expected_json: Option<String>, kind: Option<String>) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        if !valid_id(&id) || !valid_id(&step_id) || !valid_id(&criterion_id) || step_index >= 10
            || pointer.is_some() != expected_json.is_some()
            || kind.as_deref().is_some_and(|value| !matches!(value, "scalar" | "structured_exact_v1" | "numeric_range_v1" | "literal_text_v1"))
            || (kind.as_deref().is_some_and(|value| value != "scalar") && pointer.is_none())
            || pointer.as_ref().is_some_and(|value| value.len() > 300)
            || expected_json.as_ref().is_some_and(|value| value.len() > 1000) {
            return Err("goal JSON check is invalid".into());
        }
        request(&state, "POST", &format!("/v1/goals/{id}"), Some(json!({
            "action": match kind.as_deref() { Some("literal_text_v1") => "configure_text_check", Some("numeric_range_v1") => "configure_json_range_check", Some("structured_exact_v1") => "configure_json_document_check", _ => "configure_json_check" }, "step_index": step_index, "expected_step_id": step_id,
            "expected_criterion_id": criterion_id, "check_pointer": pointer, "check_expected_json": expected_json
        })))
    }
}

blocking_backend_command! {
    backend_goal_create(objective: String, acceptance_criteria: Vec<String>, priority: String, request_limit: u32, token_limit: u32, paid_authorized: bool, workforce_id: Option<String>, workforce_revision: Option<String>) state {
        if objective.trim().is_empty() || objective.len() > 3000 || acceptance_criteria.is_empty() || acceptance_criteria.len() > 10 || !matches!(priority.as_str(), "low" | "normal" | "high") || !(1..=100).contains(&request_limit) || !(100..=10000000).contains(&token_limit) { return Err("goal input is invalid".into()); }
        request(&state, "POST", "/v1/goals", Some(json!({"objective": objective, "acceptance_criteria": acceptance_criteria, "priority": priority, "request_limit": request_limit, "token_limit": token_limit, "paid_authorized": paid_authorized, "workforce_id": workforce_id, "workforce_revision": workforce_revision})))
    }
}

blocking_backend_command! {
    backend_goal_suggest_milestones(objective: String) state {
        if objective.trim().is_empty() || objective.len() > 3000 {
            return Err("goal objective is invalid".into());
        }
        request(&state, "POST", "/v1/goals/suggest-milestones", Some(json!({"objective": objective})))
    }
}

blocking_backend_command! {
    backend_goal_model_outline(objective: String, review_token: Option<String>, confirmed: bool) state {
        if objective.trim() != objective || objective.is_empty() || objective.len() > 12000 {
            return Err("goal objective is invalid".into());
        }
        let body = match review_token {
            None if !confirmed => json!({"action": "preview", "objective": objective}),
            Some(token) if confirmed && token.len() == 43 && token.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-') =>
                json!({"action": "generate", "objective": objective, "review_token": token, "confirmed": true}),
            _ => return Err("outline confirmation is invalid".into()),
        };
        request(&state, "POST", "/v1/goals/model-outline", Some(body))
    }
}

blocking_backend_command! {
    backend_goal_action(id: String, action: String, evidence: Option<String>, accepted_criteria: Option<Vec<String>>, step_index: Option<u32>, objective: Option<String>, acceptance_criteria: Option<Vec<String>>, priority: Option<String>, request_limit: Option<u32>, token_limit: Option<u32>, paid_authorized: Option<bool>, workforce_id: Option<String>, workforce_revision: Option<String>, expected_step_id: Option<String>, expected_job_id: Option<String>, revised_criterion: Option<String>, rejection_reason: Option<String>, result_sha256: Option<String>, result_excerpt: Option<String>, proposal_sha256: Option<String>, owner_note: Option<String>) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid goal identifier".into()); }
        if !matches!(action.as_str(), "start" | "resume" | "pause" | "cancel" | "accept_verified" | "accept_reviewed_tree" | "rebind_legacy" | "reject" | "modify" | "replan" | "review_recovery" | "preview_future_revision" | "save_future_revision" | "preview_successor" | "create_successor" | "preview_resume" | "reviewed_resume" | "preview_start" | "reviewed_start" | "prepare_reviewed_retry" | "preview_empty_result" | "reject_empty_result") { return Err("invalid goal action".into()); }
        let body = if action == "accept_verified" || action == "accept_reviewed_tree" || action == "rebind_legacy" {
            let step_id = expected_step_id.ok_or("expected milestone identifier is required")?;
            let job_id = expected_job_id.ok_or("expected task identifier is required")?;
            let digest = result_sha256.ok_or("task result digest is required")?;
            let excerpt = result_excerpt.ok_or("task result excerpt is required")?;
            let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
            if !valid_id(&step_id) || !valid_id(&job_id) || digest.len() != 64 || !digest.bytes().all(|byte| byte.is_ascii_hexdigit()) || !(8..=500).contains(&excerpt.len()) { return Err("verified goal evidence is invalid".into()); }
            if action == "rebind_legacy" {
                json!({"action": action, "step_index": step_index.ok_or("milestone index is required")?, "expected_step_id": step_id, "expected_job_id": job_id, "result_sha256": digest, "result_excerpt": excerpt})
            } else {
                let mut body = json!({"action": action, "evidence": evidence.unwrap_or_default(), "accepted_criteria": accepted_criteria.unwrap_or_default(), "step_index": step_index.ok_or("milestone index is required")?, "expected_step_id": step_id, "expected_job_id": job_id, "result_sha256": digest, "result_excerpt": excerpt});
                if action == "accept_reviewed_tree" {
                    let tree = proposal_sha256.ok_or("specialist tree review digest is required")?;
                    if tree.len() != 64 || !tree.bytes().all(|byte| byte.is_ascii_hexdigit()) { return Err("invalid specialist tree review".into()); }
                    body["proposal_sha256"] = json!(tree);
                }
                body
            }
        }
        else if action == "preview_empty_result" || action == "reject_empty_result" {
            let step_id = expected_step_id.ok_or("expected milestone identifier is required")?;
            let job_id = expected_job_id.ok_or("expected task identifier is required")?;
            let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
            if !valid_id(&step_id) || !valid_id(&job_id) { return Err("invalid empty-result review".into()); }
            let mut body = json!({"action": action, "step_index": step_index.ok_or("milestone index is required")?, "expected_step_id": step_id, "expected_job_id": job_id});
            if action == "reject_empty_result" {
                let digest = proposal_sha256.ok_or("review digest is required")?;
                if digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_hexdigit()) { return Err("invalid review digest".into()); }
                body["proposal_sha256"] = json!(digest);
            }
            body
        }
        else if action == "reject" {
            let step_id = expected_step_id.ok_or("expected milestone identifier is required")?;
            let job_id = expected_job_id.ok_or("expected task identifier is required")?;
            let reason = rejection_reason.ok_or("owner rejection reason is required")?;
            let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
            if !valid_id(&step_id) || !valid_id(&job_id) || reason.trim().is_empty() || reason.len() > 2000 { return Err("goal rejection is invalid".into()); }
            json!({"action": action, "step_index": step_index.ok_or("milestone index is required")?, "expected_step_id": step_id, "expected_job_id": job_id, "rejection_reason": reason})
        }
        else if action == "prepare_reviewed_retry" {
            let digest = proposal_sha256.ok_or("recovery review digest is required")?;
            if digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_hexdigit()) { return Err("invalid recovery review digest".into()); }
            json!({"action": action, "step_index": step_index.ok_or("milestone index is required")?, "proposal_sha256": digest})
        }
        else if matches!(action.as_str(), "preview_resume" | "reviewed_resume" | "preview_start" | "reviewed_start") {
            let mut body = json!({"action": action});
            if action == "reviewed_resume" || action == "reviewed_start" {
                let digest = proposal_sha256.ok_or("resume review digest is required")?;
                if digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_hexdigit()) { return Err("invalid resume review digest".into()); }
                body["proposal_sha256"] = json!(digest);
            }
            body
        }
        else if action == "preview_successor" || action == "create_successor" {
            let requests = request_limit.ok_or("successor request limit is required")?;
            let tokens = token_limit.ok_or("successor token limit is required")?;
            let note = owner_note.ok_or("successor review note is required")?;
            if !(1..=100).contains(&requests) || !(100..=10_000_000).contains(&tokens)
                || !(20..=500).contains(&note.trim().chars().count()) { return Err("invalid successor review".into()); }
            let mut body = json!({"action": action, "request_limit": requests, "token_limit": tokens, "owner_note": note});
            if action == "create_successor" {
                let digest = proposal_sha256.ok_or("successor review digest is required")?;
                if digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_hexdigit()) { return Err("invalid successor review digest".into()); }
                body["proposal_sha256"] = json!(digest);
            }
            body
        }
        else if action == "preview_future_revision" || action == "save_future_revision" {
            let step_id = expected_step_id.ok_or("expected milestone identifier is required")?;
            let criterion = revised_criterion.ok_or("revised milestone criterion is required")?;
            let note = owner_note.ok_or("owner revision reason is required")?;
            let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
            if !valid_id(&step_id) || criterion.trim().is_empty() || criterion.len() > 500 || !(20..=500).contains(&note.trim().chars().count()) { return Err("future revision is invalid".into()); }
            let mut body = json!({"action": action, "step_index": step_index.ok_or("milestone index is required")?, "expected_step_id": step_id, "revised_criterion": criterion, "owner_note": note});
            if action == "save_future_revision" {
                let digest = proposal_sha256.ok_or("future revision digest is required")?;
                if digest.len() != 64 || !digest.bytes().all(|byte| byte.is_ascii_hexdigit()) { return Err("future revision digest is invalid".into()); }
                body["proposal_sha256"] = json!(digest);
            }
            body
        }
        else if action == "replan" {
            let step_id = expected_step_id.ok_or("expected milestone identifier is required")?;
            let criterion = revised_criterion.ok_or("revised milestone criterion is required")?;
            let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
            if !valid_id(&step_id) || expected_job_id.as_deref().is_some_and(|job_id| !valid_id(job_id)) || criterion.trim().is_empty() || criterion.len() > 500 { return Err("revised milestone is invalid".into()); }
            json!({"action": action, "step_index": step_index.ok_or("milestone index is required")?, "expected_step_id": step_id, "expected_job_id": expected_job_id, "revised_criterion": criterion})
        }
        else if action == "review_recovery" {
            let step_id = expected_step_id.ok_or("expected milestone identifier is required")?;
            let job_id = expected_job_id.ok_or("expected task identifier is required")?;
            let digest = proposal_sha256.ok_or("recovery proposal digest is required")?;
            let note = owner_note.ok_or("owner recovery note is required")?;
            let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
            if !valid_id(&step_id) || !valid_id(&job_id) || digest.len() != 64 || !digest.bytes().all(|byte| byte.is_ascii_hexdigit()) || !(20..=1000).contains(&note.trim().chars().count()) { return Err("goal recovery review is invalid".into()); }
            json!({"action": action, "step_index": step_index.ok_or("milestone index is required")?, "expected_step_id": step_id, "expected_job_id": job_id, "proposal_sha256": digest, "owner_note": note})
        }
        else if action == "modify" {
            let objective = objective.ok_or("modified objective is required")?;
            let acceptance_criteria = acceptance_criteria.ok_or("modified criteria are required")?;
            let priority = priority.ok_or("modified priority is required")?;
            let request_limit = request_limit.ok_or("modified request budget is required")?;
            let token_limit = token_limit.ok_or("modified token budget is required")?;
            let paid_authorized = paid_authorized.ok_or("modified paid inference authorisation is required")?;
            if objective.trim().is_empty() || objective.len() > 3000 || acceptance_criteria.is_empty() || acceptance_criteria.len() > 10 || !matches!(priority.as_str(), "low" | "normal" | "high") || !(1..=100).contains(&request_limit) || !(100..=10000000).contains(&token_limit) { return Err("modified goal is invalid".into()); }
            json!({"action": action, "objective": objective, "acceptance_criteria": acceptance_criteria, "priority": priority, "request_limit": request_limit, "token_limit": token_limit, "paid_authorized": paid_authorized, "workforce_id": workforce_id, "workforce_revision": workforce_revision})
        } else { json!({"action": action}) };
        request(&state, "POST", &format!("/v1/goals/{id}"), Some(body))
    }
}

blocking_backend_command! {
    backend_goal_recovery_proposal(id: String) state {
        if id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid goal identifier".into()); }
        request(&state, "GET", &format!("/v1/goals/{id}/recovery-proposal"), None)
    }
}

blocking_backend_command! {
    backend_goal_reorder_future(id: String, expected_current_step: u32, expected_step_ids: Vec<String>, ordered_future_step_ids: Vec<String>) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        if !valid_id(&id) || expected_step_ids.len() < 3 || expected_step_ids.len() > 10
            || ordered_future_step_ids.len() < 2 || ordered_future_step_ids.len() >= expected_step_ids.len()
            || expected_step_ids.iter().any(|value| !valid_id(value))
            || ordered_future_step_ids.iter().any(|value| !valid_id(value)) {
            return Err("goal future order is invalid".into());
        }
        request(&state, "POST", &format!("/v1/goals/{id}"), Some(json!({
            "action": "reorder_future", "expected_current_step": expected_current_step,
            "expected_step_ids": expected_step_ids, "ordered_future_step_ids": ordered_future_step_ids,
        })))
    }
}

blocking_backend_command! {
    backend_goal_insert_prerequisite(id: String, expected_current_step: u32, expected_step_ids: Vec<String>, before_step_id: String, revised_criterion: String) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        if !valid_id(&id) || !valid_id(&before_step_id) || expected_step_ids.is_empty()
            || expected_step_ids.len() >= 10 || expected_step_ids.iter().any(|value| !valid_id(value))
            || revised_criterion.trim().is_empty() || revised_criterion.chars().count() > 500 {
            return Err("goal prerequisite review is invalid".into());
        }
        request(&state, "POST", &format!("/v1/goals/{id}"), Some(json!({
            "action": "insert_prerequisite", "expected_current_step": expected_current_step,
            "expected_step_ids": expected_step_ids, "before_step_id": before_step_id,
            "revised_criterion": revised_criterion,
        })))
    }
}

blocking_backend_command! {
    backend_goal_remove_dependency(id: String, expected_current_step: u32, expected_step_ids: Vec<String>, before_step_id: String, expected_dependencies: Vec<String>, dependency_id: String) state {
        let valid_id = |value: &str| value.len() == 36 && value.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-');
        if !valid_id(&id) || !valid_id(&before_step_id) || !valid_id(&dependency_id)
            || expected_step_ids.is_empty() || expected_step_ids.len() > 10
            || expected_dependencies.is_empty() || expected_dependencies.len() > 9
            || expected_step_ids.iter().chain(expected_dependencies.iter()).any(|value| !valid_id(value)) {
            return Err("goal dependency review is invalid".into());
        }
        request(&state, "POST", &format!("/v1/goals/{id}"), Some(json!({
            "action": "remove_dependency", "expected_current_step": expected_current_step,
            "expected_step_ids": expected_step_ids, "before_step_id": before_step_id,
            "expected_dependencies": expected_dependencies, "dependency_id": dependency_id,
        })))
    }
}

blocking_backend_command! {
    backend_goal_failed_check_review(id: String, step_id: String, job_id: String,
        review_sha256: Option<String>, confirmed: Option<bool>) state {
        let valid_id = |v: &str| v.len() == 36 && v.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-');
        if !valid_id(&id) || !valid_id(&step_id) || !valid_id(&job_id) {
            return Err("invalid goal failed-check identifiers".into());
        }
        let path = format!("/v1/goals/{id}/failed-check-review");
        if review_sha256.is_none() && confirmed.is_none() {
            return request(&state, "POST", &path, Some(json!({"action": "preview", "step_id": step_id, "job_id": job_id})));
        }
        let digest = review_sha256.ok_or("failed-check review is required")?;
        if confirmed != Some(true) || digest.len() != 64 ||
            !digest.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
            return Err("invalid failed-check confirmation".into());
        }
        request(&state, "POST", &path, Some(json!({"action": "reject", "step_id": step_id,
            "job_id": job_id, "review_sha256": digest, "confirmed": true})))
    }
}

blocking_backend_command! {
    backend_goal_add_dependency(id: String, source_step_id: String, target_step_id: String,
        reason: String, review_sha256: Option<String>, confirmed: Option<bool>) state {
        let valid_id = |v: &str| v.len() == 36 && v.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-');
        if !valid_id(&id) || !valid_id(&source_step_id) || !valid_id(&target_step_id)
            || source_step_id == target_step_id || !(20..=500).contains(&reason.trim().chars().count()) {
            return Err("invalid goal dependency review".into());
        }
        let body = match (review_sha256, confirmed) {
            (None, None) => json!({"action": "preview", "source_step_id": source_step_id,
                "target_step_id": target_step_id, "reason": reason}),
            (Some(digest), Some(true)) if digest.len() == 64
                && digest.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) =>
                json!({"action": "save", "source_step_id": source_step_id, "target_step_id": target_step_id,
                    "reason": reason, "review_sha256": digest, "confirmed": true}),
            _ => return Err("invalid goal dependency confirmation".into()),
        };
        request(&state, "POST", &format!("/v1/goals/{id}/dependency-add"), Some(body))
    }
}

blocking_backend_command! {
    backend_workforce_history(id: String) state {
        if id.is_empty() || id.len() > 64 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid workforce identifier".into()); }
        request(&state, "GET", &format!("/v1/workforce/{id}/history"), None)
    }
}

blocking_backend_command! {
    backend_workforce_preview(name: String, tasks: Vec<Value>, shared_context: String) state {
        request(&state, "POST", "/v1/workforce/preview", Some(json!({"name": name, "tasks": tasks, "shared_context": shared_context})))
    }
}

blocking_backend_command! {
    backend_workforce_save(name: String, tasks: Vec<Value>, shared_context: String) state {
        request(&state, "POST", "/v1/workforce", Some(json!({"name": name, "tasks": tasks, "shared_context": shared_context})))
    }
}

blocking_backend_command! {
    backend_workforce_delete(id: String) state {
        if id.is_empty() || id.len() > 64 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid workforce identifier".into()); }
        request(&state, "POST", &format!("/v1/workforce/{id}"), Some(json!({"action": "delete"})))
    }
}

blocking_backend_command! {
    backend_workforce_update(id: String, name: String, tasks: Vec<Value>, shared_context: String, revision: String, learning_proposal_id: Option<String>) state {
        if id.is_empty() || id.len() > 64 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid workforce identifier".into()); }
        if revision.len() != 64 || !revision.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()) { return Err("invalid team revision".into()); }
        request(&state, "POST", &format!("/v1/workforce/{id}"), Some(json!({"action": "update", "name": name, "tasks": tasks, "shared_context": shared_context, "revision": revision, "learning_proposal_id": learning_proposal_id})))
    }
}

blocking_backend_command! {
    backend_workforce_restore(id: String, version_revision: String, expected_revision: String) state {
        if id.is_empty() || id.len() > 64 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid workforce identifier".into()); }
        if [version_revision.as_str(), expected_revision.as_str()].iter().any(|revision| revision.len() != 64 || !revision.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())) { return Err("invalid workforce revision".into()); }
        request(&state, "POST", &format!("/v1/workforce/{id}"), Some(json!({"action": "restore", "version_revision": version_revision, "expected_revision": expected_revision})))
    }
}

blocking_backend_command! {
    backend_workforce_restore_requested(id: String, version_revision: String, expected_revision: String,
        proposal_id: String, review_sha256: String, confirmed: bool) state {
        if !confirmed || id.is_empty() || id.len() > 64 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')
            || proposal_id.is_empty() || proposal_id.len() > 64
            || !proposal_id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')
            || [version_revision.as_str(), expected_revision.as_str(), review_sha256.as_str()].iter()
                .any(|revision| revision.len() != 64 || !revision.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())) {
            return Err("invalid requested rollback binding".into());
        }
        request(&state, "POST", &format!("/v1/workforce/{id}"), Some(json!({
            "action": "restore_requested", "version_revision": version_revision, "expected_revision": expected_revision,
            "proposal_id": proposal_id, "review_sha256": review_sha256, "confirmed": confirmed})))
    }
}

blocking_backend_command! {
    backend_workforce_restore_recommended(id: String, version_revision: String, expected_revision: String,
        proposal_id: String, review_sha256: String) state {
        if id.is_empty() || id.len() > 64 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid workforce identifier".into()); }
        if [version_revision.as_str(), expected_revision.as_str(), review_sha256.as_str()].iter()
            .any(|revision| revision.len() != 64 || !revision.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()))
            || proposal_id.is_empty() || proposal_id.len() > 64
            || !proposal_id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
            return Err("invalid recommended rollback binding".into());
        }
        request(&state, "POST", &format!("/v1/workforce/{id}"), Some(json!({
            "action": "restore_recommended", "version_revision": version_revision,
            "expected_revision": expected_revision, "proposal_id": proposal_id, "review_sha256": review_sha256})))
    }
}

blocking_backend_command! {
    backend_task_action(
        action: String,
        task_id: Option<String>,
        prompt: Option<String>,
        schedule: Option<String>,
    ) state {
        if action == "cancel" {
            let id = task_id.ok_or("task id is required")?;
            return request(
                &state,
                "POST",
                &format!("/v1/tasks/{id}"),
                Some(json!({"action": "cancel"})),
            );
        }
        request(
            &state,
            "POST",
            "/v1/tasks",
            Some(json!({"action": action, "prompt": prompt, "schedule": schedule})),
        )
    }
}

blocking_backend_command! {
    backend_skills() state {
        request(&state, "GET", "/v1/skills", None)
    }
}

blocking_backend_command! {
    backend_skill_draft(name: String, description: String, instructions: String, source_workforce: Option<Value>, source_workflow: Option<Value>) state {
        if source_workforce.is_some() && source_workflow.is_some() { return Err("skill draft has conflicting sources".into()); }
        let mut body = json!({"name": name, "description": description, "instructions": instructions});
        if let Some(source) = source_workforce {
            let outcome = source.get("outcome_sha256").and_then(Value::as_str).ok_or("skill candidate outcome digest is invalid")?;
            if source.as_object().is_none_or(|fields| fields.len() != 4)
                || outcome.len() != 64 || !outcome.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)) {
                return Err("skill candidate source is invalid".into());
            }
            body["source_workforce"] = source;
        }
        if let Some(source) = source_workflow {
            let id = source.get("workflow_id").and_then(Value::as_str).ok_or("workflow skill candidate source is invalid")?;
            let digest = source.get("sha256").and_then(Value::as_str).ok_or("workflow skill candidate source is invalid")?;
            let outcome = source.get("outcome_sha256").and_then(Value::as_str).ok_or("workflow skill candidate outcome digest is invalid")?;
            if source.as_object().is_none_or(|fields| fields.len() != 3)
                || id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-')
                || [digest, outcome].iter().any(|value| value.len() != 64 || !value.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))) {
                return Err("workflow skill candidate source is invalid".into());
            }
            body["source_workflow"] = source;
        }
        request(&state, "POST", "/v1/skills/draft", Some(body))
    }
}

blocking_backend_command! {
    backend_skill_draft_revision(source_name: String, source_sha256: String, name: String, description: String, instructions: String) state {
        request(&state, "POST", "/v1/skills/draft-revision", Some(json!({"source_name": source_name, "source_sha256": source_sha256, "name": name, "description": description, "instructions": instructions})))
    }
}

blocking_backend_command! {
    backend_skill_inspect(name: String) state {
        if name.trim().is_empty() || name.len() > 120 { return Err("skill name is invalid".into()); }
        request(&state, "GET", &format!("/v1/skills/{}/inspect", encode_query(&name)), None)
    }
}

blocking_backend_command! {
    backend_skill_selection_review(name: String, prompt: String) state {
        if name.is_empty() || name.len() > 64 || !name.bytes().all(|c|
            c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-' || c == b'_')
            || prompt.trim().is_empty() || prompt.chars().count() > 4000 || prompt.contains('\0') {
            return Err("invalid local skill selection review".into());
        }
        request(&state, "POST", &format!("/v1/skills/{name}/selection-review"), Some(json!({"prompt": prompt})))
    }
}

blocking_backend_command! {
    backend_skill_revision_activation(name: String, review_sha256: Option<String>, confirmed: Option<bool>) state {
        if name.is_empty() || name.len() > 64 || !name.bytes().all(|c|
            c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-') {
            return Err("skill name is invalid".into());
        }
        let path = format!("/v1/skills/{name}/revision-activation");
        if review_sha256.is_none() && confirmed.is_none() {
            return request(&state, "GET", &path, None);
        }
        let digest = review_sha256.ok_or("skill activation review is required")?;
        if confirmed != Some(true) || digest.len() != 64 ||
            !digest.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)) {
            return Err("skill activation confirmation is invalid".into());
        }
        request(&state, "POST", &path, Some(json!({"review_sha256": digest, "confirmed": true})))
    }
}

blocking_backend_command! {
    backend_skill_revision_rollback(name: String, review_sha256: Option<String>, confirmed: Option<bool>) state {
        if name.is_empty() || name.len() > 64 || !name.bytes().all(|c|
            c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-') {
            return Err("skill name is invalid".into());
        }
        let path = format!("/v1/skills/{name}/revision-rollback");
        if review_sha256.is_none() && confirmed.is_none() {
            return request(&state, "GET", &path, None);
        }
        let digest = review_sha256.ok_or("skill rollback review is required")?;
        if confirmed != Some(true) || digest.len() != 64 ||
            !digest.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)) {
            return Err("skill rollback confirmation is invalid".into());
        }
        request(&state, "POST", &path, Some(json!({"review_sha256": digest, "confirmed": true})))
    }
}

blocking_backend_command! {
    backend_skill_lifecycle_history(name: String, before: Option<i64>) state {
        if name.is_empty() || name.len() > 64 || !name.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-') {
            return Err("skill name is invalid".into());
        }
        if before.is_some_and(|cursor| !(1..=9007199254740991).contains(&cursor)) {
            return Err("skill lifecycle cursor is invalid".into());
        }
        let suffix = before.map(|cursor| format!("?before={cursor}")).unwrap_or_default();
        request(&state, "GET", &format!("/v1/skills/{}/lifecycle-history{suffix}", encode_query(&name)), None)
    }
}

blocking_backend_command! {
    backend_skill_revision_history(name: String, before: Option<i64>) state {
        if name.is_empty() || name.len() > 64 || !name.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-') {
            return Err("skill name is invalid".into());
        }
        if before.is_some_and(|cursor| !(1..=9007199254740991).contains(&cursor)) {
            return Err("skill history cursor is invalid".into());
        }
        let suffix = before.map(|cursor| format!("?before={cursor}")).unwrap_or_default();
        request(&state, "GET", &format!("/v1/skills/{}/revision-history{suffix}", encode_query(&name)), None)
    }
}

blocking_backend_command! {
    backend_skill_action(
        name: String,
        action: String,
        sha256: Option<String>,
    ) state {
        if name.trim().is_empty()
            || name.len() > 120
            || !matches!(action.as_str(), "enable" | "disable")
        {
            return Err("skill action is invalid".into());
        }
        request(
            &state,
            "POST",
            &format!("/v1/skills/{}", encode_query(&name)),
            Some(json!({"action": action, "sha256": sha256})),
        )
    }
}

blocking_backend_command! {
    backend_integrations() state {
        request(&state, "GET", "/v1/integrations", None)
    }
}

blocking_backend_command! {
    backend_integration_history(name: String, before: Option<String>) state {
        if name.is_empty() || name.len() > 120 || !name.as_bytes()[0].is_ascii_lowercase()
            || !name.bytes().all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit() || byte == b'-')
        {
            return Err("integration name is invalid".into());
        }
        if before.as_ref().is_some_and(|value| value.starts_with('0') || value.len() > 19
            || !value.bytes().all(|byte| byte.is_ascii_digit()) || value.parse::<i64>().is_err())
        {
            return Err("integration history cursor is invalid".into());
        }
        let query = before.map(|value| format!("?before={value}")).unwrap_or_default();
        request(&state, "GET", &format!("/v1/integrations/{name}/history{query}"), None)
    }
}

blocking_backend_command! {
    backend_connections() state request(&state, "GET", "/v1/connections", None)
}

blocking_backend_command! {
    backend_connection_readiness(id: String) state {
        if id.is_empty() || id.len() > 64 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid connection identifier".into()); }
        request(&state, "GET", &format!("/v1/connections/{id}/readiness"), None)
    }
}

blocking_backend_command! {
    backend_connection_compatibility(id: String) state {
        if id.is_empty() || id.len() > 64 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') { return Err("invalid connection identifier".into()); }
        request(&state, "GET", &format!("/v1/connections/{id}/compatibility"), None)
    }
}

blocking_backend_command! {
    backend_chatgpt_accounts() state request(&state, "GET", "/v1/chatgpt/accounts", None)
}

blocking_backend_command! {
    backend_chatgpt_select_account(client_id: String) state {
        if client_id.len() > 256 || !client_id.starts_with("oaiapp_") || !client_id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-') { return Err("invalid ChatGPT registration".into()); }
        request(&state, "POST", "/v1/chatgpt/accounts/select", Some(json!({"client_id": client_id})))
    }
}

blocking_backend_command! {
    backend_chatgpt_refresh(client_id: String) state {
        if client_id.len() > 256 || !client_id.starts_with("oaiapp_") || !client_id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-') { return Err("invalid ChatGPT registration".into()); }
        request(&state, "POST", "/v1/chatgpt/refresh", Some(json!({"client_id": client_id})))
    }
}

blocking_backend_command! {
    backend_chatgpt_auth_start(request_plan: bool, client_id: Option<String>) state {
        if client_id.as_ref().is_some_and(|id| id.len() > 256 || !id.starts_with("oaiapp_")) { return Err("invalid ChatGPT registration".into()); }
        request(&state, "POST", "/v1/chatgpt/auth/start", Some(json!({"request_plan": request_plan, "client_id": client_id})))
    }
}

blocking_backend_command! {
    backend_chatgpt_auth_status(flow_id: String) state {
        if flow_id.is_empty() || flow_id.len() > 128 || !flow_id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_') { return Err("invalid ChatGPT flow identifier".into()); }
        request(&state, "GET", &format!("/v1/chatgpt/auth/status?flow_id={}", encode_query(&flow_id)), None)
    }
}

blocking_backend_command! {
    backend_chatgpt_auth_cancel(flow_id: String) state {
        if flow_id.is_empty() || flow_id.len() > 128 || !flow_id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_') { return Err("invalid ChatGPT flow identifier".into()); }
        request(&state, "POST", "/v1/chatgpt/auth/cancel", Some(json!({"flow_id": flow_id})))
    }
}

blocking_backend_command! {
    backend_chatgpt_disconnect(client_id: String) state {
        if client_id.len() > 256 || !client_id.starts_with("oaiapp_") || !client_id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-') { return Err("invalid ChatGPT registration".into()); }
        request(&state, "POST", "/v1/chatgpt/disconnect", Some(json!({"client_id": client_id})))
    }
}

blocking_backend_command! {
    backend_openrouter_oauth_status() state request(&state, "GET", "/v1/openrouter/oauth/status", None)
}

blocking_backend_command! {
    backend_openrouter_oauth_start(replace_existing: bool) state {
        request(&state, "POST", "/v1/openrouter/oauth/start", Some(json!({"replace_existing": replace_existing})))
    }
}

blocking_backend_command! {
    backend_openrouter_oauth_complete(flow_id: String, code: String) state {
        if flow_id.len() != 32 || !flow_id.bytes().all(|b| b.is_ascii_hexdigit()) || code.is_empty() || code.len() > 2048 { return Err("invalid OpenRouter sign-in details".into()); }
        request(&state, "POST", "/v1/openrouter/oauth/complete", Some(json!({"flow_id": flow_id, "code": code})))
    }
}

blocking_backend_command! {
    backend_openrouter_oauth_cancel(flow_id: String) state {
        if flow_id.len() != 32 || !flow_id.bytes().all(|b| b.is_ascii_hexdigit()) { return Err("invalid OpenRouter sign-in attempt".into()); }
        request(&state, "POST", "/v1/openrouter/oauth/cancel", Some(json!({"flow_id": flow_id})))
    }
}

blocking_backend_command! {
    backend_openrouter_oauth_disconnect() state request(&state, "POST", "/v1/openrouter/oauth/disconnect", Some(json!({})))
}

blocking_backend_command! {
    backend_connection_save(connection: Value) state request(&state, "POST", "/v1/connections", Some(connection))
}

blocking_backend_command! {
    backend_connection_revoke(id: String) state {
        if id.is_empty() || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') { return Err("invalid connection identifier".into()); }
        request(&state, "POST", &format!("/v1/connections/{id}"), Some(json!({"action": "revoke"})))
    }
}

blocking_backend_command! {
    backend_connection_request(id: String, action: String, model: Option<String>, prompt: Option<String>) state {
        if id.is_empty() || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') || !["health", "execute", "agent-card", "chat-delegate"].contains(&action.as_str()) { return Err("invalid connection request".into()); }
        let body = if action == "health" || action == "agent-card" { json!({}) } else { json!({"model": model, "prompt": prompt}) };
        request(&state, "POST", &format!("/v1/connections/{id}/{action}"), Some(body))
    }
}

blocking_backend_command! {
    backend_agent_delegate(id: String, task_url: String, prompt: String) state {
        if id.is_empty() || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') { return Err("invalid connection identifier".into()); }
        request(&state, "POST", &format!("/v1/connections/{id}/delegate"), Some(json!({"task_url": task_url, "prompt": prompt})))
    }
}

blocking_backend_command! {
    backend_agent_task(id: String, task_url: String, task_id: String, action: String, max_polls: u32) state {
        if id.is_empty() || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-') || !["get", "cancel"].contains(&action.as_str()) { return Err("invalid agent task request".into()); }
        request(&state, "POST", &format!("/v1/connections/{id}/task"), Some(json!({"task_url": task_url, "task_id": task_id, "action": action, "max_polls": max_polls})))
    }
}

blocking_backend_command! {
    backend_voice_capabilities() state {
        request(&state, "GET", "/v1/voice/capabilities", None)
    }
}

blocking_backend_command! {
    backend_voice_devices() state {
        request(&state, "GET", "/v1/voice/devices", None)
    }
}

blocking_backend_command! {
    backend_voice_transcribe(
        path: String,
        model: String,
    ) state {
        request(
            &state,
            "POST",
            "/v1/voice/transcribe",
            Some(json!({"path": path, "model": model})),
        )
    }
}

blocking_backend_command! {
    backend_voice_record(
        path: String,
        duration_seconds: f64,
        device: Option<i32>,
    ) state {
        request(
            &state,
            "POST",
            "/v1/voice/record",
            Some(json!({"path": path, "duration_seconds": duration_seconds, "device": device})),
        )
    }
}

fn valid_voice_session_id(id: &str) -> bool {
    let bytes = id.as_bytes();
    bytes.len() == 36 && bytes.iter().enumerate().all(|(index, byte)| {
        if matches!(index, 8 | 13 | 18 | 23) { *byte == b'-' }
        else { byte.is_ascii_digit() || (b'a'..=b'f').contains(byte) }
    }) && bytes[14] == b'4' && matches!(bytes[19], b'8' | b'9' | b'a' | b'b')
}

blocking_backend_command! {
    backend_voice_meeting_record(path: String, duration_seconds: u32, session_id: String, device: Option<u32>, device_name: Option<String>, device_hostapi: Option<u32>) state {
        let identity = match (device, device_name, device_hostapi) {
            (None, None, None) => None,
            (Some(_), Some(name), Some(hostapi)) if !name.trim().is_empty() && name.chars().count() <= 200 =>
                Some(json!({"name": name, "hostapi": hostapi})),
            _ => return Err("invalid local recording device".into()),
        };
        if !valid_voice_session_id(&session_id) || !(5..=300).contains(&duration_seconds) || path.len() > 400 {
            return Err("invalid local recording session".into());
        }
        request(&state, "POST", "/v1/voice/record", Some(json!({
            "path": path, "duration_seconds": duration_seconds, "device": device, "device_identity": identity, "session_id": session_id
        })))
    }
}

blocking_backend_command! {
    backend_voice_meeting_stop(session_id: String) state {
        if !valid_voice_session_id(&session_id) { return Err("invalid local recording session".into()); }
        request(&state, "POST", "/v1/voice/record/stop", Some(json!({"session_id": session_id})))
    }
}

blocking_backend_command! {
    backend_voice_speak(
        text: String,
        output_path: Option<String>,
    ) state {
        request(
            &state,
            "POST",
            "/v1/voice/speak",
            Some(json!({"text": text, "output_path": output_path})),
        )
    }
}

blocking_backend_command! {
    backend_browser_local_html_review(path: String) state {
        if path.trim().is_empty() || path.len() > 400 || path.chars().any(char::is_control) ||
            !matches!(path.to_ascii_lowercase().rsplit('.').next(), Some("html" | "htm")) {
            return Err("choose one workspace HTML file".into());
        }
        request(&state, "POST", "/v1/browser/local-html/review", Some(json!({ "path": path })))
    }
}

blocking_backend_command! {
    backend_browser_fetch(url: String, request_id: String) state {
        if url.trim().is_empty() || url.len() > 2048 || request_id.len() != 36 || !request_id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') {
            return Err("public page URL is invalid".into());
        }
        request(&state, "POST", "/v1/browser/fetch", Some(json!({"url": url, "request_id": request_id})))
    }
}

blocking_backend_command! {
    backend_browser_cancel(request_id: String) state {
        if request_id.len() != 36 || !request_id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') {
            return Err("browser request identifier is invalid".into());
        }
        request(&state, "POST", "/v1/browser/cancel", Some(json!({"request_id": request_id})))
    }
}

blocking_backend_command! {
    backend_browser_sources_clear() state {
        request(&state, "POST", "/v1/browser/sources/clear", Some(json!({})))
    }
}

blocking_backend_command! {
    backend_workflows() state {
        request(&state, "GET", "/v1/workflows", None)
    }
}

blocking_backend_command! {
    backend_workflow_from_task(task_id: String, transforms: Vec<String>) state {
        if task_id.is_empty() || task_id.len() > 100 { return Err("task identifier is invalid".into()); }
        request(&state, "POST", "/v1/workflows/from-task/preview", Some(json!({"task_id": task_id, "transforms": transforms})))
    }
}

blocking_backend_command! {
    backend_workflow_from_description(description: String) state {
        if description.trim().is_empty() || description.len() > 10_000 {
            return Err("workflow instructions are invalid".into());
        }
        request(&state, "POST", "/v1/workflows/from-description/preview", Some(json!({"description": description})))
    }
}

blocking_backend_command! {
    backend_workflow_text_preview(definition: Value) state {
        if !definition.is_object() { return Err("workflow definition is invalid".into()); }
        request(&state, "POST", "/v1/workflows/text-preview", Some(json!({"definition": definition})))
    }
}

blocking_backend_command! {
    backend_workflow_preview(definition: Value) state {
        if !definition.is_object() { return Err("workflow definition is invalid".into()); }
        request(&state, "POST", "/v1/workflows/preview", Some(json!({"definition": definition})))
    }
}

blocking_backend_command! {
    backend_workflow_save(
        name: String,
        definition: Value,
        id: Option<String>,
    ) state {
        if name.trim().is_empty() || name.len() > 200 || !definition.is_object() {
            return Err("workflow definition is invalid".into());
        }
        request(
            &state,
            "POST",
            "/v1/workflows",
            Some(json!({"name": name, "definition": definition, "id": id})),
        )
    }
}

blocking_backend_command! {
    backend_workflow_run(
        id: String,
    ) state {
        if id.trim().is_empty() || id.len() > 100 {
            return Err("workflow id is invalid".into());
        }
        request(
            &state,
            "POST",
            &format!("/v1/workflows/{id}/run"),
            Some(json!({})),
        )
    }
}

blocking_backend_command! {
    backend_workflow_cancel(
        run_id: String,
    ) state {
        if run_id.trim().is_empty() || run_id.len() > 100 {
            return Err("workflow run id is invalid".into());
        }
        request(
            &state,
            "POST",
            &format!("/v1/workflow-runs/{run_id}/cancel"),
            Some(json!({})),
        )
    }
}

blocking_backend_command! {
    backend_workflow_schedule(
        id: String,
        schedule: String,
    ) state {
        if id.trim().is_empty() || id.len() > 100 || schedule.trim().is_empty() || schedule.len() > 200
        {
            return Err("workflow schedule is invalid".into());
        }
        request(
            &state,
            "POST",
            &format!("/v1/workflows/{id}/schedule"),
            Some(json!({"schedule": schedule})),
        )
    }
}

blocking_backend_command! {
    backend_workflow_runs(
        id: String,
    ) state {
        if id.trim().is_empty() || id.len() > 100 {
            return Err("workflow id is invalid".into());
        }
        request(&state, "GET", &format!("/v1/workflows/{id}/runs"), None)
    }
}

blocking_backend_command! {
    backend_workflow_skill_draft(id: String) state {
        if id.len() != 36 || !id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') {
            return Err("workflow id is invalid".into());
        }
        request(&state, "GET", &format!("/v1/workflows/{id}/skill-draft"), None)
    }
}

blocking_backend_command! {
    backend_integration_action(
        name: String,
        action: String,
    ) state {
        if name.trim().is_empty()
            || name.len() > 120
            || !matches!(action.as_str(), "install" | "enable" | "disable" | "revoke")
        {
            return Err("integration action is invalid".into());
        }
        request(
            &state,
            "POST",
            &format!("/v1/integrations/{}", encode_query(&name)),
            Some(json!({"action": action})),
        )
    }
}

#[tauri::command]
async fn backend_sessions(app: AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(&state, "GET", "/v1/sessions", None)
    })
    .await
    .map_err(|error| format!("session list task failed: {error}"))?
}

#[tauri::command]
async fn backend_temporary_session_start(expires_after_seconds: u64, app: AppHandle) -> Result<Value, String> {
    if ![300, 900, 1800, 3600].contains(&expires_after_seconds) {
        return Err("Temporary conversation duration is invalid".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(&state, "POST", "/v1/chat/temporary/start", Some(json!({ "expires_after_seconds": expires_after_seconds })))
    })
    .await
    .map_err(|_| "Temporary conversation worker stopped unexpectedly".to_string())?
}

#[tauri::command]
async fn backend_temporary_session_clear(session_id: String, app: AppHandle) -> Result<Value, String> {
    if session_id.len() != 36 || !session_id.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') {
        return Err("temporary conversation id is invalid".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(&state, "POST", "/v1/chat/temporary/clear", Some(json!({"session_id": session_id})))
    })
    .await
    .map_err(|_| "Temporary conversation worker stopped unexpectedly".to_string())?
}

#[tauri::command]
async fn backend_session(session_id: String, app: AppHandle) -> Result<Value, String> {
    if session_id.trim().is_empty() || session_id.len() > 200 {
        return Err("session id is invalid".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(&state, "GET", &format!("/v1/sessions/{session_id}"), None)
    })
    .await
    .map_err(|_| "Session worker stopped unexpectedly".to_string())?
}

#[tauri::command]
async fn backend_session_branch(session_id: String, app: AppHandle) -> Result<Value, String> {
    if session_id.trim().is_empty()
        || session_id.len() > 64
        || !session_id
            .chars()
            .all(|character| character.is_ascii_alphanumeric() || matches!(character, '-' | '_'))
    {
        return Err("session id is invalid".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        request(
            &state,
            "POST",
            &format!("/v1/sessions/{session_id}/branch"),
            Some(json!({})),
        )
    })
    .await
    .map_err(|_| "Conversation branch worker stopped unexpectedly".to_string())?
}

#[tauri::command]
#[allow(clippy::too_many_arguments)]
async fn backend_session_queue(
    session_id: String,
    action: String,
    item_id: Option<String>,
    content: Option<String>,
    position: Option<u64>,
    attachment_paths: Option<Vec<String>>,
    attachment_file: Option<Value>,
    attachment_files: Option<Vec<Value>>,
    attachment_snapshot: Option<Value>,
    app: AppHandle,
) -> Result<Value, String> {
    if session_id.is_empty() || session_id.len() > 64
        || !session_id.bytes().all(|c| c.is_ascii_hexdigit() || c == b'-' || c == b'_') {
        return Err("session id is invalid".into());
    }
    if !matches!(action.as_str(), "list" | "add" | "update" | "remove" | "move" | "claim" | "retry" | "review" | "complete" | "read_attachment") {
        return Err("queue action is invalid".into());
    }
    if content.as_ref().is_some_and(|value| value.chars().count() > 8000)
        || item_id.as_ref().is_some_and(|value| value.len() > 64)
        || attachment_paths.as_ref().is_some_and(|paths| paths.is_empty() || paths.len() > 3
            || paths.iter().any(|path| path.is_empty() || path.len() > 400))
        || position.is_some_and(|value| value >= 50) {
        return Err("queue action parameters are invalid".into());
    }
    let valid_file = |file: &Value| file.as_object().is_some_and(|object| {
            object.len() == 3 && object.get("name").and_then(Value::as_str).is_some_and(|s| !s.is_empty() && s.len() <= 128)
                && object.get("content").and_then(Value::as_str).is_some_and(|s| !s.is_empty() && s.len() <= 4000)
                && object.get("sha256").and_then(Value::as_str).is_some_and(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))
        });
    if let Some(file) = attachment_file.as_ref() {
        let valid = action == "add" && attachment_paths.is_none() && attachment_files.is_none() && valid_file(file);
        if !valid { return Err("invalid queued text file".into()); }
    }
    if let Some(files) = attachment_files.as_ref() {
        let mut names = std::collections::HashSet::new();
        let valid = action == "add" && attachment_paths.is_none() && attachment_file.is_none()
            && (2..=3).contains(&files.len()) && files.iter().all(|file| valid_file(file)
                && file.get("name").and_then(Value::as_str).is_some_and(|name| names.insert(name.to_ascii_lowercase())))
            && files.iter().filter_map(|file| file.get("content").and_then(Value::as_str)).map(str::len).sum::<usize>() <= 8000;
        if !valid { return Err("invalid queued text files".into()); }
    }
    if let Some(snapshot) = attachment_snapshot.as_ref() {
        let valid = matches!(action.as_str(), "claim" | "retry") && snapshot.as_object().is_some_and(|object| {
            let valid_metadata = |file: &Value| file.as_object().is_some_and(|file| {
                    file.len() == 3 && file.get("path").and_then(Value::as_str).is_some_and(|s| !s.is_empty() && s.len() <= 128)
                        && file.get("sha256").and_then(Value::as_str).is_some_and(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))
                        && file.get("bytes").and_then(Value::as_u64).is_some_and(|n| (1..=4000).contains(&n))
                });
            object.len() == 2 && match object.get("version").and_then(Value::as_u64) {
                Some(3) => object.get("file").is_some_and(valid_metadata),
                Some(4) => object.get("files").and_then(Value::as_array).is_some_and(|files|
                    (2..=3).contains(&files.len()) && files.iter().all(valid_metadata)
                    && files.iter().filter_map(|f| f.get("bytes").and_then(Value::as_u64)).sum::<u64>() <= 8000),
                _ => false,
            }
        });
        if !valid { return Err("invalid queued file snapshot".into()); }
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        if action == "list" {
            request(&state, "GET", &format!("/v1/sessions/{session_id}/queue"), None)
        } else {
            let mut body = serde_json::Map::new();
            body.insert("action".into(), json!(action));
            if let Some(id) = item_id { body.insert("id".into(), json!(id)); }
            if let Some(text) = content { body.insert("content".into(), json!(text)); }
            if let Some(index) = position { body.insert("position".into(), json!(index)); }
            if let Some(paths) = attachment_paths { body.insert("attachment_paths".into(), json!(paths)); }
            if let Some(file) = attachment_file { body.insert("attachment_file".into(), file); }
            if let Some(files) = attachment_files { body.insert("attachment_files".into(), json!(files)); }
            if let Some(snapshot) = attachment_snapshot { body.insert("attachment_snapshot".into(), snapshot); }
            request(&state, "POST", &format!("/v1/sessions/{session_id}/queue"), Some(Value::Object(body)))
        }
    })
    .await
    .map_err(|_| "Conversation queue worker stopped unexpectedly".to_string())?
}

blocking_backend_command! {
    backend_queue_reconciliation(session_id: String, id: String, snapshot_sha256: Option<String>, confirmed: Option<bool>) state {
        if session_id.is_empty() || session_id.len() > 64
            || !session_id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-')
            || id.len() != 36 || !id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
            return Err("invalid queued-send review identifier".into());
        }
        let body = match (snapshot_sha256, confirmed) {
            (None, None) => json!({"id": id, "action": "preview"}),
            (Some(digest), Some(true)) if digest.len() == 64
                && digest.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) =>
                json!({"id": id, "action": "confirm", "snapshot_sha256": digest, "confirmed": true}),
            _ => return Err("invalid queued-send review confirmation".into()),
        };
        request(&state, "POST", &format!("/v1/sessions/{session_id}/queue-reconciliation"), Some(body))
    }
}

blocking_backend_command! {
    backend_set_content_preference(
        preference: String,
    ) state {
        request(
            &state,
            "POST",
            "/v1/settings",
            Some(json!({"content_preference": preference})),
        )
    }
}

fn main() {
    let state = BackendState {
        child: Mutex::new(None),
        token: token(),
        stopping: AtomicBool::new(false),
        exiting: AtomicBool::new(false),
        starting: AtomicBool::new(false),
        restart_attempts: AtomicU32::new(0),
        launched_at: Instant::now(),
    };
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|_, _, _| {}))
        .plugin(tauri_plugin_clipboard_manager::init())
        .manage(state)
        .on_page_load(|webview, payload| {
            use tauri::webview::PageLoadEvent;
            static STARTED: AtomicBool = AtomicBool::new(false);
            static FINISHED: AtomicBool = AtomicBool::new(false);
            let url = payload.url();
            let local_page = (url.scheme() == "tauri" && url.host_str() == Some("localhost"))
                || (matches!(url.scheme(), "http" | "https") && url.host_str() == Some("tauri.localhost"))
                || (cfg!(debug_assertions) && url.scheme() == "http" && url.host_str() == Some("localhost"));
            if webview.label() != "main" || !local_page {
                return;
            }
            let phase = match payload.event() {
                PageLoadEvent::Started if !STARTED.swap(true, Ordering::SeqCst) => "started",
                PageLoadEvent::Finished if !FINISHED.swap(true, Ordering::SeqCst) => "finished",
                _ => return,
            };
            let elapsed = webview.app_handle().state::<BackendState>().launched_at.elapsed().as_millis();
            // Record only the first local page phases. Never log the URL.
            supervisor_log(&format!("main page load {phase} elapsed_ms={elapsed}"));
        })
        .setup(|app| {
            supervisor_log(&format!(
                "setup entered elapsed_ms={}",
                app.state::<BackendState>()
                    .launched_at
                    .elapsed()
                    .as_millis()
            ));
            let startup_handle = app.handle().clone();
            supervisor_log(&format!(
                "backend startup scheduled elapsed_ms={}",
                app.state::<BackendState>().launched_at.elapsed().as_millis()
            ));
            // One background thread owns initial startup and subsequent supervision.
            // The first health check is due two seconds after scheduling. If
            // startup takes longer, check immediately after it finishes.
            thread::spawn(move || {
                let first_check = Instant::now() + Duration::from_secs(2);
                let started = retry_initial_backend_start(|attempt| {
                    let state = startup_handle.state::<BackendState>();
                    match start_backend(&startup_handle, &state) {
                        Ok(()) => {
                            eprintln!("OMNI-X backend startup succeeded on attempt {attempt}");
                            true
                        }
                        Err(error) => {
                            eprintln!("OMNI-X backend startup attempt {attempt} failed: {error}");
                            supervisor_log(&format!("startup attempt={attempt} failed: {error}"));
                            false
                        }
                    }
                }, thread::sleep);
                if !started {
                    supervisor_log(
                        "backend startup exhausted bounded attempts; desktop remains available",
                    );
                }
                thread::sleep(first_check.saturating_duration_since(Instant::now()));
                loop {
                    let handle = &startup_handle;
                    let state = handle.state::<BackendState>();
                    if state.stopping.load(Ordering::SeqCst) {
                        break;
                    }
                    let needs_restart = if state.starting.load(Ordering::SeqCst) {
                        false
                    } else {
                        let (child_present, child_exited, wait_failed) =
                            if let Ok(mut child) = state.child.lock() {
                                match child.as_mut() {
                                    Some(value) => match value.try_wait() {
                                        Ok(Some(_)) => {
                                            supervisor_log("owned backend exited; scheduling recovery");
                                            *child = None;
                                            (true, true, false)
                                        }
                                        Ok(None) => (true, false, false),
                                        Err(_) => {
                                            // Keep the owned handle. Treating an
                                            // observation failure as process exit
                                            // loses our only reliable cleanup path
                                            // and can launch a competing backend.
                                            supervisor_log("owned backend wait failed; retaining process ownership and deferring recovery");
                                            (true, false, true)
                                        }
                                    },
                                    None => (false, false, false),
                                }
                            } else {
                                // A poisoned lock makes child ownership unknown;
                                // fail closed instead of starting a second backend.
                                (true, false, true)
                            };
                        should_restart(
                            child_present,
                            child_exited,
                            wait_failed,
                            state.stopping.load(Ordering::SeqCst),
                        )
                    };
                    if needs_restart {
                        let attempt = state.restart_attempts.fetch_add(1, Ordering::SeqCst) + 1;
                        if attempt <= 3 {
                            eprintln!("OMNI-X backend recovery attempt {attempt}/3");
                            supervisor_log(&format!("recovery attempt={attempt}"));
                            match start_backend(handle, &state) {
                                Ok(()) => {
                                    state.restart_attempts.store(0, Ordering::SeqCst);
                                    eprintln!("OMNI-X backend recovery succeeded");
                                    supervisor_log("recovery succeeded");
                                }
                                Err(error) => {
                                    eprintln!(
                                        "OMNI-X backend recovery attempt {attempt} failed: {error}"
                                    );
                                    supervisor_log(&format!(
                                        "recovery failed attempt={attempt}: {error}"
                                    ));
                                }
                            }
                        } else {
                            eprintln!("OMNI-X backend recovery stopped after 3 failed attempts");
                            supervisor_log("recovery stopped after 3 attempts");
                        }
                    }
                    thread::sleep(Duration::from_secs(2));
                }
            });
            // Use the same configured window and capabilities as automatic
            // creation while backend startup proceeds independently.
            supervisor_log(&format!(
                "window build started elapsed_ms={}",
                app.state::<BackendState>()
                    .launched_at
                    .elapsed()
                    .as_millis()
            ));
            #[cfg(windows)]
            let build_cpu_start = window_build_cpu_sample();
            #[cfg(windows)]
            let build_io_start = startup_io::sample();
            let window_result = tauri::WebviewWindowBuilder::from_config(
                app.handle(),
                &app.config().app.windows[0],
            )
            // Keep the HWND hidden until the native event loop has processed
            // its Ready event and can dispatch close messages normally.
            .and_then(|builder| builder.visible(false).build());
            #[cfg(windows)]
            let build_io_end = startup_io::sample();
            #[cfg(windows)]
            let build_cpu_end = window_build_cpu_sample();
            #[cfg(windows)]
            let build_io_marker = match (build_io_start, build_io_end) {
                (Some(start), Some(end)) => end
                    .delta(start)
                    .map(|delta| delta.marker())
                    .unwrap_or_else(|| "desktop_io=unavailable".into()),
                _ => "desktop_io=unavailable".into(),
            };
            supervisor_log(&format!(
                "window builder returned elapsed_ms={}",
                app.state::<BackendState>()
                    .launched_at
                    .elapsed()
                    .as_millis()
            ));
            #[cfg(windows)]
            match (build_cpu_start.as_ref(), build_cpu_end.as_ref()) {
                (Some(start), Some(end)) => match window_build_cpu_delta(start, end) {
                    Some((thread_ms, process_ms, system_busy_percent)) => supervisor_log(&format!(
                        "window builder CPU ui_thread_ms={thread_ms} desktop_process_ms={process_ms} system_busy_percent={system_busy_percent} {build_io_marker} (system-wide CPU; desktop-only I/O, not disk-only)"
                    )),
                    None => supervisor_log(&format!(
                        "window builder CPU sample unavailable {build_io_marker}"
                    )),
                },
                _ => supervisor_log(&format!(
                    "window builder CPU sample unavailable {build_io_marker}"
                )),
            }
            let window = match window_result {
                Ok(window) => window,
                Err(error) => {
                    shutdown_backend(&app.state::<BackendState>());
                    return Err(error.into());
                }
            };
            #[cfg(windows)]
            {
                use windows_sys::Win32::UI::Shell::SetWindowSubclass;
                let hwnd = match window.hwnd() {
                    Ok(hwnd) => hwnd.0,
                    Err(error) => {
                        shutdown_backend(&app.state::<BackendState>());
                        return Err(error.into());
                    }
                };
                let app_reference = Box::into_raw(Box::new(app.handle().clone()));
                let installed = unsafe {
                    SetWindowSubclass(
                        hwnd,
                        Some(native_window_subclass_proc),
                        WINDOW_CLOSE_SUBCLASS_ID,
                        app_reference as usize,
                    )
                };
                if installed == 0 {
                    unsafe { drop(Box::from_raw(app_reference)) };
                    shutdown_backend(&app.state::<BackendState>());
                    return Err("could not install the native Windows close handler".into());
                }
                supervisor_log(&format!(
                    "native Windows close handler installed on hidden main window hwnd=0x{:X}",
                    hwnd as usize
                ));
            }
            #[cfg(not(windows))]
            let _ = window;
            supervisor_log(&format!(
                "window build completed hidden elapsed_ms={}",
                app.state::<BackendState>()
                    .launched_at
                    .elapsed()
                    .as_millis()
            ));
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::Focused(focused) = event {
                // Correlate native focus changes with the packaged UI's
                // foreground HWND evidence. This records no window title,
                // focused control, user input or external process details.
                let state = window.app_handle().state::<BackendState>();
                supervisor_log(&format!(
                    "main window focused={} elapsed_ms={}",
                    focused,
                    state.launched_at.elapsed().as_millis()
                ));
            }
            if let WindowEvent::CloseRequested { api, .. } = event {
                supervisor_log("native CloseRequested event received");
                let state = window.app_handle().state::<BackendState>();
                if !should_prevent_native_close(state.exiting.load(Ordering::SeqCst)) {
                    // Permit a close event emitted while the native runtime
                    // processes an already-authorised exit request.
                    supervisor_log("allowing native close after backend shutdown");
                } else {
                    // Shutdown may wait for a stalled backend. Keep it off the
                    // window thread while the application remains responsive.
                    api.prevent_close();
                    begin_backend_shutdown(window.app_handle().clone());
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            screen_png_export::save_reviewed_screen_png,
            workspace_profile_export::save_workspace_profile_export,
            migration_markdown_export::save_reviewed_migration_markdown,
            skill_markdown_export::save_reviewed_skill_markdown,
            studio_markdown_export::save_reviewed_studio_markdown,
            guardian_markdown_export::save_reviewed_guardian_markdown,
            migration_source_picker::pick_migration_source,
            meeting_json_export::save_reviewed_meeting_json,
            update_rollback_export::save_update_rollback_worksheet,
            reviewed_json_export::save_reviewed_json,
            unsent_draft_export::save_unsent_chat_draft,
            local_resource_metrics,
            frontend_ready,
            frontend_chat_ready,
            backend_status,
            backend_chat,
            backend_chat_stream,
            backend_council_preview,
            backend_council,
            backend_stop,
            backend_approvals,
            backend_approval_decide,
            backend_settings,
            backend_diagnostics,
            backend_models,
            backend_nemotron_local_catalogue,
            backend_model_routing_preview,
            backend_model_tool_probe,
            backend_set_model,
            backend_set_provider,
            backend_set_nemotron_local_endpoint,
            backend_set_nemotron_local_thinking,
            backend_set_nemotron_local_usage,
            backend_provider_credentials,
            backend_provider_credential_action,
            backend_set_mode,
            backend_set_workspace_runtime,
            backend_backup_notes,
            backend_backup_export,
            backend_backup_compare,
            backend_backup_session_differences,
            backend_backup_rekey,
            backend_backup_stage,
            backend_backup_verify_stage,
            backend_backup_stage_diagnose,
            backend_backup_review,
            backend_brain_notes,
            backend_brain_graph,
            backend_brain_canvas,
            backend_brain_save_canvas,
            backend_memory_suggestions,
            backend_memory_decide,
            backend_brain_search,
            backend_brain_semantic_search,
            backend_brain_universal_search,
            backend_brain_note_search_page,
            backend_brain_inspect,
            backend_brain_note,
            backend_brain_save,
            backend_brain_create,
            backend_brain_attachments,
            backend_screen_clipboard_ocr,
            backend_screen_ocr_prerequisites,
            backend_brain_history,
            backend_brain_history_version,
            backend_brain_from_session,
            backend_brain_document,
            backend_brain_import_conversations,
            backend_brain_conversation_coverage,
            backend_brain_search_message_pages,
            backend_brain_search_visible_conversations,
            backend_brain_search_conversations,
            backend_brain_inspect_conversation,
            backend_brain_migration_branches,
            backend_brain_import_migration_branch,
            backend_brain_inspect_message_fragment,
            backend_brain_inspect_message_window,
            backend_brain_inspect_complete_part,
            backend_brain_import_complete_part,
            backend_brain_locate_reviewed_conversation,
            backend_brain_find_conversation_duplicates,
            backend_brain_import_conversation,
            backend_brain_import_conversation_excerpt,
            backend_brain_import_message_window,
            backend_brain_import_message_fragment,
            backend_brain_import_multi_window,
            backend_custom_instructions,
            backend_goal_dispatch_window,
            backend_goal_window_renewal,
            backend_goal_allowance_review,
            backend_proactive_assistance,
            backend_brain_import_conversation_batch,
            backend_brain_inspect_markdown,
            backend_brain_inspect_markdown_page,
            backend_brain_inspect_markdown_selection,
            backend_brain_import_markdown_selection,
            backend_brain_import_markdown,
            backend_tasks,
            backend_task_detail,
            backend_brain_memory_item,
            backend_learning,
            backend_learning_evaluate,
            backend_learning_decide,
            backend_learning_correct_rating,
            backend_security_workspace,
            backend_schedules,
            backend_schedule_action,
            backend_swarm_start,
            backend_swarm_status,
            backend_workforce,
            backend_workforce_learning,
            backend_workforce_skill_candidate,
            backend_workforce_learning_analyze,
            backend_workforce_proposal_decide,
            backend_workforce_proposal_history,
            backend_workforce_proposal_comparison,
            backend_workforce_trial,
            backend_workforce_restored_decision,
            backend_workforce_monitor_decision,
            backend_workforce_monitor_rebaseline,
            backend_workforce_outcome_page,
            backend_workforce_matched_page,
            backend_workforce_reconsider,
            backend_workforce_proposal_inbox,
            backend_workforce_reconsideration_inbox,
            backend_goals,
            backend_goals_page,
            backend_goal_evidence_bindings,
            backend_goal_dependency_impact,
            backend_goal_check_retry,
            backend_goal_evidence_repair,
            backend_goal_replan_suggestion,
            backend_goal_result_review,
            backend_goal_result_check,
            backend_goal_execution_preview,
            backend_goal_history_page,
            backend_goal_create,
            backend_goal_configure_json_check,
            backend_goal_future_milestone,
            backend_goal_suggest_milestones,
            backend_goal_model_outline,
            backend_goal_action,
            backend_goal_recovery_proposal,
            backend_goal_recovery_inspection,
            backend_goal_reorder_future,
            backend_goal_insert_prerequisite,
            backend_goal_remove_dependency,
            backend_goal_add_dependency,
            backend_goal_failed_check_review,
            backend_workforce_history,
            backend_workforce_preview,
            backend_workforce_save,
            backend_workforce_delete,
            backend_workforce_update,
            backend_workforce_restore,
            backend_workforce_restore_recommended,
            backend_workforce_restore_requested,
            backend_task_action,
            backend_skills,
            backend_skill_draft,
            backend_skill_draft_revision,
            backend_skill_action,
            backend_skill_inspect,
            backend_skill_selection_review,
            backend_skill_revision_history,
            backend_skill_lifecycle_history,
            backend_skill_revision_rollback,
            backend_skill_revision_activation,
            backend_integrations,
            backend_integration_history,
            backend_connections,
            backend_connection_readiness,
            backend_connection_compatibility,
            backend_chatgpt_accounts,
            backend_chatgpt_select_account,
            backend_chatgpt_refresh,
            backend_chatgpt_auth_start,
            backend_chatgpt_auth_status,
            backend_chatgpt_auth_cancel,
            backend_chatgpt_disconnect,
            backend_openrouter_oauth_status,
            backend_openrouter_oauth_start,
            backend_openrouter_oauth_complete,
            backend_openrouter_oauth_cancel,
            backend_openrouter_oauth_disconnect,
            backend_connection_save,
            backend_connection_revoke,
            backend_connection_request,
            backend_agent_delegate,
            backend_agent_task,
            backend_voice_capabilities,
            backend_voice_devices,
            backend_voice_transcribe,
            backend_voice_record,
            backend_voice_meeting_record,
            backend_voice_meeting_stop,
            backend_voice_speak,
            backend_browser_local_html_review,
            backend_browser_fetch,
            backend_browser_cancel,
            backend_browser_sources_clear,
            backend_workflows,
            backend_workflow_from_task,
            backend_workflow_from_description,
            backend_workflow_text_preview,
            backend_workflow_preview,
            backend_workflow_save,
            backend_workflow_run,
            backend_workflow_cancel,
            backend_workflow_schedule,
            backend_workflow_runs,
            backend_workflow_skill_draft,
            backend_integration_action,
            backend_sessions,
            backend_temporary_session_start,
            backend_temporary_session_clear,
            backend_session_branch,
            backend_session_queue,
            backend_queue_reconciliation,
            backend_session,
            backend_set_content_preference
        ])
        .build(tauri::generate_context!())
        .expect("error while building OMNI-X")
        .run(|app, event| match event {
            tauri::RunEvent::Ready => {
                // Do not expose an HWND while Tauri is still unwinding its
                // startup/Ready callback. An immediate WM_CLOSE in that
                // interval can be consumed by the native creation pump before
                // Tauri's window event handler is servicing the event loop.
                // Queue visibility onto the next main-thread turn instead.
                let handle = app.clone();
                if let Err(error) = app.run_on_main_thread(move || {
                    match handle.get_webview_window("main") {
                        Some(window) => {
                            #[cfg(windows)]
                            match window.hwnd() {
                                Ok(hwnd) => {
                                    let installed = install_related_ui_thread_window_subclasses(&handle, hwnd.0 as isize);
                                    supervisor_log(&format!("related UI-thread close hooks installed before first show count={installed}"));
                                }
                                Err(error) => {
                                    supervisor_log(&format!("could not enumerate related close windows: {error}"));
                                    handle.exit(1);
                                    return;
                                }
                            }
                            match window.show() {
                                Ok(()) => supervisor_log("main window shown after event loop ready"),
                                Err(error) => {
                                    supervisor_log(&format!("main window show failed: {error}"));
                                    handle.exit(1);
                                    return;
                                }
                            }
                            // WebView2 may create its visible top-level host only
                            // when the Tauri window is shown. Re-enumerate after
                            // show so Process.MainWindowHandle's eventual close
                            // target receives the same early shutdown hook.
                            #[cfg(windows)]
                            match window.hwnd() {
                                Ok(hwnd) => {
                                    let installed = install_related_ui_thread_window_subclasses(&handle, hwnd.0 as isize);
                                    supervisor_log(&format!("related UI-thread close hooks installed after first show count={installed}"));
                                }
                                Err(error) => {
                                    supervisor_log(&format!("could not enumerate close windows after first show: {error}"));
                                    handle.exit(1);
                                }
                            }
                        }
                        None => {
                            supervisor_log("main window missing after event loop ready");
                            handle.exit(1);
                        }
                    }
                }) {
                    supervisor_log(&format!("could not queue main window show: {error}"));
                    app.exit(1);
                }
            }
            tauri::RunEvent::ExitRequested { code, .. } => {
                supervisor_log(&format!("Tauri ExitRequested observed code={code:?}"));
            }
            tauri::RunEvent::Exit => supervisor_log("Tauri Exit event observed"),
            _ => {}
        });
}

#[cfg(test)]
mod tests {
    use super::{pid_is_in_ancestry, random_token, should_restart, terminate_authenticated_orphan};
    use std::{
        io::{Read, Write},
        net::{TcpListener, TcpStream},
        sync::{atomic::AtomicBool, Mutex},
        time::{Duration, Instant},
    };

    fn backend_state() -> super::BackendState {
        super::BackendState {
            child: Mutex::new(None),
            token: "synthetic-probe-token".into(),
            stopping: AtomicBool::new(false),
            exiting: AtomicBool::new(false),
            starting: AtomicBool::new(false),
            restart_attempts: std::sync::atomic::AtomicU32::new(0),
            launched_at: Instant::now(),
        }
    }

    #[test]
    fn resource_cpu_normalisation_uses_cores_and_rejects_invalid_samples() {
        assert_eq!(super::cpu_usage_percent(10_000_000, 1.0, 1), Some(100.0));
        assert_eq!(super::cpu_usage_percent(10_000_000, 1.0, 4), Some(25.0));
        assert_eq!(super::cpu_usage_percent(0, 0.0, 4), None);
        assert_eq!(super::cpu_usage_percent(10_000_000, 1.0, 0), None);
    }

    #[test]
    fn gpu_monitor_only_aggregates_omni_x_3d_engine_instances() {
        let process_ids = [42, 43].into_iter().collect();
        let engines = [
            (
                "pid_42_luid_0x00000000_0x0000_phys_0_eng_1_engtype_3D",
                22.5,
            ),
            (
                "pid_43_luid_0x00000000_0x0000_phys_0_eng_2_engtype_3D",
                18.0,
            ),
            (
                "pid_999_luid_0x00000000_0x0000_phys_0_eng_1_engtype_3D",
                80.0,
            ),
            (
                "pid_42_luid_0x00000000_0x0000_phys_0_eng_3_engtype_Copy",
                40.0,
            ),
        ];
        assert_eq!(
            super::gpu_engine_usage_percent(engines, &process_ids),
            Some(40.5)
        );
        assert_eq!(
            super::gpu_engine_usage_percent(
                [("pid_999_luid_0_eng_1_engtype_3D", 25.0)],
                &process_ids
            ),
            None
        );
        assert_eq!(
            super::gpu_engine_usage_percent(
                [
                    ("pid_42_luid_0_eng_1_engtype_3D", 80.0),
                    ("pid_43_luid_0_eng_2_engtype_3D", 80.0)
                ],
                &process_ids
            ),
            Some(100.0)
        );
    }

    #[cfg(windows)]
    #[test]
    fn resource_filetime_combines_high_and_low_words() {
        assert_eq!(
            super::filetime_ticks(0x1234_5678, 0x9abc_def0),
            0x1234_5678_9abc_def0
        );
    }

    #[cfg(windows)]
    #[test]
    fn window_build_cpu_deltas_separate_app_work_from_system_busy_time() {
        use super::{window_build_cpu_delta, WindowBuildCpuSample};
        let start = WindowBuildCpuSample {
            thread_ticks: 10_000,
            process_ticks: 30_000,
            system_idle_ticks: 500,
            system_kernel_ticks: 1_000,
            system_user_ticks: 1_000,
        };
        let end = WindowBuildCpuSample {
            thread_ticks: 40_000,
            process_ticks: 130_000,
            system_idle_ticks: 1_000,
            system_kernel_ticks: 2_000,
            system_user_ticks: 2_000,
        };
        assert_eq!(window_build_cpu_delta(&start, &end), Some((3, 10, 75)));
        assert_eq!(
            window_build_cpu_delta(
                &start,
                &WindowBuildCpuSample {
                    system_idle_ticks: 3_000,
                    ..end
                }
            ),
            None
        );
        assert_eq!(
            window_build_cpu_delta(
                &start,
                &WindowBuildCpuSample {
                    thread_ticks: 0,
                    ..end
                }
            ),
            None
        );
    }

    #[cfg(windows)]
    #[test]
    fn resource_monitor_reports_this_process_without_enumerating_other_apps() {
        let sample = super::windows_process_tree_metrics();
        assert!(sample.process_count >= 1);
        assert!(sample.memory_bytes > 0);
        assert!(
            sample.gpu_percent.is_none() || sample.gpu_percent.is_some_and(|value| value <= 100.0)
        );
    }

    #[test]
    fn close_is_vetoed_during_cleanup_but_allowed_after_exit_authorisation() {
        assert!(super::should_prevent_native_close(false));
        assert!(!super::should_prevent_native_close(true));
    }

    #[test]
    fn frontend_entry_timing_requires_ordered_bounded_navigation_offsets() {
        assert!(super::valid_frontend_entry(10, 500, 600, 400));
        assert!(super::valid_frontend_entry(10, 500, 600, 10));
        assert!(!super::valid_frontend_entry(10, 500, 600, 9));
        assert!(!super::valid_frontend_entry(10, 500, 600, 501));
        assert!(!super::valid_frontend_entry(10, 500, 499, 400));
        assert!(!super::valid_frontend_entry(10, 500, 120_001, 400));
    }

    #[cfg(windows)]
    #[test]
    fn close_fallback_requires_authorised_live_owned_window() {
        use super::may_close_owned_main_window;
        assert!(may_close_owned_main_window(true, 7, 42, 42, true));
        assert!(!may_close_owned_main_window(false, 7, 42, 42, true));
        assert!(!may_close_owned_main_window(true, 0, 42, 42, true));
        assert!(!may_close_owned_main_window(true, 7, 43, 42, true));
        assert!(!may_close_owned_main_window(true, 7, 0, 0, true));
        assert!(!may_close_owned_main_window(true, 7, 42, 42, false));
    }

    fn serve_probe(
        listener: TcpListener,
        response_status: &str,
        response_body: &str,
    ) -> std::thread::JoinHandle<()> {
        let status = response_status.to_string();
        let body = response_body.to_string();
        std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0u8; 2048];
            let count = stream.read(&mut request).unwrap();
            let text = String::from_utf8_lossy(&request[..count]);
            assert!(text.contains("Authorization: Bearer synthetic-probe-token"));
            let response = format!(
                "HTTP/1.1 {status}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                body.len()
            );
            stream.write_all(response.as_bytes()).unwrap();
        })
    }

    #[test]
    fn chat_error_preserves_session_without_changing_other_errors() {
        let value = serde_json::json!({"error": "fixture failure", "session_id": "session-1", "activity": ["Thinking"]});
        let encoded = super::backend_error("/v1/chat", &value);
        let parsed: serde_json::Value = serde_json::from_str(&encoded).unwrap();
        assert_eq!(parsed["omnix_chat_error"], "fixture failure");
        assert_eq!(parsed["session_id"], "session-1");
        assert_eq!(parsed["activity"], serde_json::json!(["Thinking"]));
        assert_eq!(super::backend_error("/v1/tasks", &value), "fixture failure");
    }

    #[test]
    fn backend_request_accepts_created_resource_statuses_and_rejects_errors() {
        assert!(super::is_success_status("HTTP/1.1 200 OK"));
        assert!(super::is_success_status("HTTP/1.1 201 Created"));
        assert!(!super::is_success_status("HTTP/1.1 401 Unauthorized"));
        assert!(!super::is_success_status("HTTP/1.1 500 Internal Server Error"));
        assert!(!super::is_success_status("malformed response"));
    }

    #[test]
    fn backend_response_read_is_bounded_and_validates_utf8() {
        assert_eq!(
            super::read_bounded_response(&b"hello"[..], 5).unwrap(),
            "hello"
        );
        assert!(super::read_bounded_response(&b"too long"[..], 3)
            .unwrap_err()
            .contains("size limit"));
        assert!(super::read_bounded_response(&b"\xff"[..], 3)
            .unwrap_err()
            .contains("UTF-8"));
    }

    #[test]
    fn startup_probe_uses_authenticated_health_on_the_single_port_connection() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let address = listener.local_addr().unwrap();
        let server = serve_probe(listener, "200 OK", r#"{"status":"ok","pid":12}"#);
        let result = super::startup_health_probe_at(&backend_state(), address).unwrap();
        assert_eq!(result.unwrap()["pid"], 12);
        server.join().unwrap();
    }

    #[test]
    fn loopback_request_accepts_authenticated_created_response() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let address = listener.local_addr().unwrap();
        let server = serve_probe(
            listener,
            "201 Created",
            r#"{"session_id":"00000000-0000-4000-8000-000000000001","expires_after_seconds":900}"#,
        );
        let stream = TcpStream::connect(address).unwrap();
        let state = backend_state();
        let result = super::request_on_stream(
            stream,
            &state,
            "POST",
            "/v1/chat/temporary/start",
            Some(serde_json::json!({"expires_after_seconds":900})),
            Duration::from_secs(2),
            false,
        )
        .unwrap();
        assert_eq!(result["expires_after_seconds"], 900);
        assert_eq!(result["session_id"], "00000000-0000-4000-8000-000000000001");
        server.join().unwrap();
    }

    #[test]
    fn startup_probe_treats_connection_refused_as_available() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let address = listener.local_addr().unwrap();
        drop(listener);
        assert!(super::startup_health_probe_at(&backend_state(), address)
            .unwrap()
            .is_none());
    }

    #[test]
    fn startup_probe_fails_closed_for_an_unauthenticated_listener() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let address = listener.local_addr().unwrap();
        let server = serve_probe(listener, "401 Unauthorized", r#"{"error":"unauthorized"}"#);
        assert!(super::startup_health_probe_at(&backend_state(), address)
            .unwrap_err()
            .contains("occupied but did not return authenticated backend health"));
        server.join().unwrap();
    }

    #[test]
    fn startup_probe_has_an_absolute_response_deadline() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let address = listener.local_addr().unwrap();
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0u8; 2048];
            let _ = stream.read(&mut request).unwrap();
            let headers = b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\nConnection: close\r\n\r\n";
            stream.write_all(headers).unwrap();
            for _ in 0..8 {
                std::thread::sleep(Duration::from_millis(150));
                if stream.write_all(b"x").is_err() {
                    break;
                }
            }
        });
        let started = Instant::now();
        let result = super::startup_health_probe_at(&backend_state(), address);
        assert!(result.is_err());
        assert!(started.elapsed() < Duration::from_secs(2));
        let _ = server.join();
    }

    #[test]
    fn shutdown_rejects_a_trickling_response_at_the_absolute_deadline() {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let address = listener.local_addr().unwrap();
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0u8; 2048];
            let _ = stream.read(&mut request).unwrap();
            let body = b"{\"ok\":true}";
            let header = format!("HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len());
            if stream.write_all(header.as_bytes()).is_err() { return; }
            for byte in body {
                std::thread::sleep(Duration::from_millis(40));
                if stream.write_all(&[*byte]).is_err() { return; }
            }
        });
        let stream = TcpStream::connect(address).unwrap();
        let result = super::request_on_stream(
            stream, &backend_state(), "POST", "/v1/shutdown", Some(serde_json::json!({})),
            Duration::from_millis(180), false,
        );
        assert!(result.is_err(), "a trickling shutdown response must expire");
        server.join().unwrap();
    }

    #[test]
    fn generated_ipc_tokens_are_distinct_and_well_formed() {
        let first = random_token().expect("OS randomness");
        let second = random_token().expect("OS randomness");
        assert_eq!(first.len(), 64);
        assert!(first.bytes().all(|byte| byte.is_ascii_hexdigit()));
        assert_ne!(first, second);
    }

    #[test]
    fn supervisor_starts_when_no_child_exists() {
        assert!(should_restart(false, false, false, false));
    }

    #[test]
    fn supervisor_restarts_after_unexpected_exit() {
        assert!(should_restart(true, true, false, false));
    }

    #[test]
    fn supervisor_does_not_restart_live_child_or_during_shutdown() {
        assert!(!should_restart(true, false, false, false));
        assert!(!should_restart(true, false, true, false));
        assert!(!should_restart(false, true, false, true));
    }

    #[test]
    fn initial_start_retries_only_until_success_or_the_fixed_limit() {
        let mut attempts = Vec::new();
        let mut pauses = Vec::new();
        assert!(super::retry_initial_backend_start(
            |attempt| {
                attempts.push(attempt);
                attempt == 2
            },
            |duration| pauses.push(duration),
        ));
        assert_eq!(attempts, [1, 2]);
        assert_eq!(pauses, [Duration::from_millis(500)]);

        attempts.clear();
        pauses.clear();
        assert!(!super::retry_initial_backend_start(
            |attempt| {
                attempts.push(attempt);
                false
            },
            |duration| pauses.push(duration),
        ));
        assert_eq!(attempts, [1, 2, 3]);
        assert_eq!(pauses, [Duration::from_millis(500); 3]);
    }

    #[test]
    fn orphan_cleanup_never_targets_desktop_process() {
        assert!(terminate_authenticated_orphan(std::process::id(), 1).is_err());
    }

    #[cfg(windows)]
    #[test]
    fn owned_child_cleanup_stops_the_spawned_process() {
        use std::os::windows::process::CommandExt;
        use std::process::Command;
        let mut child = Command::new("powershell.exe")
            .args([
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Start-Sleep -Seconds 30",
            ])
            .creation_flags(0x0800_0000)
            .spawn()
            .expect("start owned test process");
        super::stop_owned_child(&mut child);
        assert!(child.try_wait().expect("check owned child").is_some());
    }

    #[test]
    fn packaged_backend_descendant_is_owned_but_unrelated_pid_is_not() {
        let parent = |pid| match pid {
            300 => Some(200),
            200 => Some(100),
            900 => Some(800),
            _ => None,
        };
        assert!(pid_is_in_ancestry(300, 100, parent));
        assert!(!pid_is_in_ancestry(900, 100, parent));
    }
}
