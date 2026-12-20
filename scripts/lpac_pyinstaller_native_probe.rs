//! Hosted-only native loader comparison. No Python, Winsock or CRT imports.
//! The executable and fixed Python DLL are staged together by the CI wrapper.
#![no_std]
#![no_main]

use core::{ffi::c_void, panic::PanicInfo, ptr};

#[link(name = "kernel32")]
extern "system" {
    fn GetModuleFileNameW(module: *mut c_void, path: *mut u16, size: u32) -> u32;
    fn SetDllDirectoryW(path: *const u16) -> i32;
    fn LoadLibraryExW(path: *const u16, file: *mut c_void, flags: u32) -> *mut c_void;
    fn FreeLibrary(module: *mut c_void) -> i32;
    fn GetLastError() -> u32;
    fn ExitProcess(code: u32) -> !;
}

const CAPACITY: usize = 32768;
static mut TARGET: [u16; CAPACITY] = [0; CAPACITY];
static mut LOADED: [u16; CAPACITY] = [0; CAPACITY];

fn error_category(error: u32) -> u32 {
    match error {
        5 => 80, 126 => 81, 1114 => 82, 14000..=14100 => 84,
        193 => 85, 87 => 86, 577 => 87, _ => 83,
    }
}

// Paths originate only from this executable's location. No arguments,
// environment-provided paths, Python exports or persistent policy changes.
unsafe fn probe() -> u32 {
    let target = ptr::addr_of_mut!(TARGET).cast::<u16>();
    let loaded = ptr::addr_of_mut!(LOADED).cast::<u16>();
    let length = GetModuleFileNameW(ptr::null_mut(), target, CAPACITY as u32) as usize;
    if length == 0 || length >= CAPACITY { return 93; }
    let Some(separator) = (0..length).rev().find(|&i| *target.add(i) == b'\\' as u16) else { return 93; };
    let mut end = separator + 1;
    let directory = b"_internal";
    let suffix = b"\\python313.dll";
    if end + directory.len() + suffix.len() >= CAPACITY { return 93; }
    for &byte in directory { *target.add(end) = byte as u16; end += 1; }
    *target.add(end) = 0;
    if SetDllDirectoryW(target) == 0 { return 99; }
    for &byte in suffix { *target.add(end) = byte as u16; end += 1; }
    *target.add(end) = 0;
    // PyInstaller 6.22.3 uses LOAD_WITH_ALTERED_SEARCH_PATH for this load.
    let module = LoadLibraryExW(target, ptr::null_mut(), 0x0008);
    if module.is_null() { return error_category(GetLastError()); }
    let actual = GetModuleFileNameW(module, loaded, CAPACITY as u32) as usize;
    let mut result = if actual == 0 || actual >= CAPACITY { 98 } else if actual != end { 97 } else { 0 };
    if result == 0 {
        for i in 0..end {
            let fold = |value: u16| if (65..=90).contains(&value) { value + 32 } else { value };
            if fold(*target.add(i)) != fold(*loaded.add(i)) { result = 97; break; }
        }
    }
    FreeLibrary(module);
    result
}

#[no_mangle]
pub unsafe extern "system" fn mainCRTStartup() -> ! { ExitProcess(probe()) }

#[panic_handler]
fn panic(_: &PanicInfo) -> ! { unsafe { ExitProcess(98) } }
