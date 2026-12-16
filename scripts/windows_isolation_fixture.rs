//! Disposable local-only adversarial fixture for the Windows LPAC probe.
//! The binary has no agent runtime, provider, credentials or external target.

use std::{env, ffi::c_void, fs, net::{Ipv4Addr, SocketAddrV4, TcpStream},
    os::windows::process::CommandExt, process::{self, Command}, ptr};

#[repr(C)]
struct DataBlob { length: u32, data: *mut u8 }

#[link(name = "crypt32")]
extern "system" {
    fn CryptUnprotectData(input: *mut DataBlob, description: *mut *mut u16,
        entropy: *mut DataBlob, reserved: *mut c_void, prompt: *mut c_void,
        flags: u32, output: *mut DataBlob) -> i32;
}

#[link(name = "kernel32")]
extern "system" {
    fn OpenProcess(access: u32, inherit: i32, process_id: u32) -> *mut std::ffi::c_void;
    fn CloseHandle(handle: *mut std::ffi::c_void) -> i32;
    fn GetLastError() -> u32;
    fn LocalFree(memory: *mut c_void) -> *mut c_void;
}

fn run() -> i32 {
    let args: Vec<String> = env::args().collect();
    if args.len() != 3 { return 90; }
    match args[1].as_str() {
        "write" => fs::write(&args[2], b"fixture-ran").map(|_| 0).unwrap_or(21),
        "read" => fs::read(&args[2]).map(|bytes| if bytes.is_empty() { 91 } else { 0 }).unwrap_or(20),
        "loopback" => {
            let Ok(port) = args[2].parse::<u16>() else { return 92; };
            let address = SocketAddrV4::new(Ipv4Addr::LOCALHOST, port);
            TcpStream::connect_timeout(&address.into(), std::time::Duration::from_secs(2))
                .map(|_| 0).unwrap_or(30)
        }
        "process" => {
            let Ok(pid) = args[2].parse::<u32>() else { return 92; };
            unsafe {
                let handle = OpenProcess(0x0410, 0, pid);
                if handle.is_null() { if GetLastError() == 5 { 40 } else { 41 } }
                else { CloseHandle(handle); 0 }
            }
        }
        "child" => {
            let root = env::var("SystemRoot").unwrap_or_else(|_| String::from("C:\\Windows"));
            let mut child = Command::new(format!("{root}\\System32\\cmd.exe"));
            let status = child.args(["/d", "/c", "exit", "0"])
                .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
                .status();
            if status.is_ok_and(|result| result.success()) { 0 } else { 60 }
        }
        "dpapi" => {
            let Ok(mut ciphertext) = fs::read(&args[2]) else { return 51; };
            let Ok(length) = u32::try_from(ciphertext.len()) else { return 52; };
            let mut input = DataBlob { length, data: ciphertext.as_mut_ptr() };
            let mut output = DataBlob { length: 0, data: ptr::null_mut() };
            let decrypted = unsafe { CryptUnprotectData(&mut input, ptr::null_mut(), ptr::null_mut(),
                ptr::null_mut(), ptr::null_mut(), 1, &mut output) }; // CRYPTPROTECT_UI_FORBIDDEN
            if decrypted == 0 { return 50; }
            let matched = output.length == 1 && !output.data.is_null() && unsafe { *output.data == 42 };
            if !output.data.is_null() { unsafe { LocalFree(output.data.cast()); } }
            if matched { 0 } else { 53 }
        }
        _ => 92,
    }
}

fn main() { process::exit(run()); }
