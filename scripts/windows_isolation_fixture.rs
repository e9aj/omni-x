//! Disposable local-only adversarial fixture for the Windows LPAC probe.
//! The binary has no agent runtime, provider, credentials or external target.

use std::{env, ffi::{c_void, CString}, fs, io::Read,
    os::windows::{ffi::OsStrExt, fs::OpenOptionsExt, process::CommandExt}, process::{self, Command}, ptr};

#[repr(C)]
struct DataBlob { length: u32, data: *mut u8 }

#[repr(C)]
struct SockAddrIn { family: u16, port: u16, address: [u8; 4], zero: [u8; 8] }

#[repr(C)]
struct UnicodeString { length: u16, maximum_length: u16, buffer: *const u16 }

#[repr(C)]
struct ObjectAttributes {
    length: u32, root_directory: *mut c_void, object_name: *const UnicodeString,
    attributes: u32, security_descriptor: *mut c_void, security_quality_of_service: *mut c_void,
}

#[repr(C)]
struct ActCtx {
    size: u32, flags: u32, source: *const u16, architecture: u16, language: u16,
    assembly_directory: *const u16, resource_name: *const u16,
    application_name: *const u16, module: *mut c_void,
}

#[link(name = "ws2_32")]
extern "system" {
    fn WSAStartup(version: u16, data: *mut c_void) -> i32;
    fn WSACleanup() -> i32;
    fn WSAGetLastError() -> i32;
    fn socket(family: i32, kind: i32, protocol: i32) -> usize;
    fn connect(socket: usize, address: *const SockAddrIn, length: i32) -> i32;
    fn closesocket(socket: usize) -> i32;
}

// CPython's socket module requests Winsock 1.1 during import. This diagnostic
// only starts and cleans up Winsock. It creates no socket and contacts no host.
fn winsock_startup_only(version: u16) -> i32 {
    let mut data = [0usize; 64];
    unsafe {
        let result = WSAStartup(version, data.as_mut_ptr().cast());
        if result != 0 { return result; }
        if WSACleanup() != 0 { return 19999; }
    }
    0
}

fn local_loopback(port: u16) -> i32 {
    // Use the native Winsock result. Rust's connect_timeout panicked in the
    // first hosted LPAC run, which cannot establish a network boundary.
    let mut data = [0usize; 64]; // aligned storage larger than WSADATA
    unsafe {
        let startup_error = WSAStartup(0x0202, data.as_mut_ptr().cast());
        if startup_error != 0 { return 20_000 + startup_error; }
        let stream = socket(2, 1, 6); // AF_INET, SOCK_STREAM, IPPROTO_TCP
        if stream == usize::MAX {
            let error = WSAGetLastError();
            WSACleanup();
            return 30_000 + error;
        }
        let address = SockAddrIn {
            family: 2, port: port.to_be(), address: [127, 0, 0, 1], zero: [0; 8]
        };
        let connected = connect(stream, &address, std::mem::size_of::<SockAddrIn>() as i32);
        let error = if connected == 0 { 0 } else { WSAGetLastError() };
        closesocket(stream);
        WSACleanup();
        match error { 0 => 0, 10013 => 30, _ => 40_000 + error } // WSAEACCES is the required denial
    }
}

fn decrypt_dpapi(path: &str) -> i32 {
    let Ok(mut ciphertext) = fs::read(path) else { return 51; };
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

#[link(name = "crypt32")]
extern "system" {
    fn CryptUnprotectData(input: *mut DataBlob, description: *mut *mut u16,
        entropy: *mut DataBlob, reserved: *mut c_void, prompt: *mut c_void,
        flags: u32, output: *mut DataBlob) -> i32;
}

#[link(name = "kernel32")]
extern "system" {
    fn OpenProcess(access: u32, inherit: i32, process_id: u32) -> *mut std::ffi::c_void;
    fn LoadLibraryW(path: *const u16) -> *mut c_void;
    fn LoadLibraryExW(path: *const u16, file: *mut c_void, flags: u32) -> *mut c_void;
    fn FreeLibrary(module: *mut c_void) -> i32;
    fn GetProcAddress(module: *mut c_void, name: *const u8) -> *mut c_void;
    fn GetModuleFileNameW(module: *mut c_void, path: *mut u16, size: u32) -> u32;
    fn CloseHandle(handle: *mut std::ffi::c_void) -> i32;
    fn GetLastError() -> u32;
    fn LocalFree(memory: *mut c_void) -> *mut c_void;
    fn SetCurrentDirectoryW(path: *const u16) -> i32;
    fn SetDllDirectoryW(path: *const u16) -> i32;
    fn CreateActCtxW(context: *const ActCtx) -> *mut c_void;
    fn ReleaseActCtx(context: *mut c_void);
}

// The fixture is staged beside _internal. LOCALAPPDATA points to the host's
// profile under LPAC, and does not identify the protected runtime directory.
fn staged_internal() -> Option<std::path::PathBuf> {
    let executable = env::current_exe().ok()?;
    Some(executable.parent()?.join("_internal"))
}

// Fixed hosted diagnostic only. The load scope is limited to the DLL's own
// directory and System32 for this call. Verify the returned image path so a
// previously loaded same-name module cannot be mistaken for the staged file.
fn probe_staged_runtime(name: &str) -> i32 {
    // Fixed diagnostic names only, never a caller-supplied path.
    let name = match name {
        "vcruntime140.dll" => "vcruntime140.dll",
        "vcruntime140_1.dll" => "vcruntime140_1.dll",
        "python313.dll" => "python313.dll",
        "libffi-8.dll" => "libffi-8.dll",
        _ => return 92,
    };
    let Some(internal) = staged_internal() else { return 91; };
    let image = internal.join(name);
    match fs::File::open(&image) {
        Ok(_) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return 89,
        Err(error) if error.raw_os_error() == Some(5) => return 80,
        Err(_) => return 91,
    }
    let wide: Vec<u16> = image.as_os_str().encode_wide().chain(Some(0)).collect();
    unsafe {
        let module = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x0900);
        if module.is_null() {
            let error = GetLastError();
            return if error == 127 { 88 } else { diagnostic_load_error(error) };
        }
        let mut actual = vec![0u16; 32768];
        let length = GetModuleFileNameW(module, actual.as_mut_ptr(), actual.len() as u32) as usize;
        let result = if length == 0 || length >= actual.len() { 98 } else {
            use std::os::windows::ffi::OsStringExt;
            let actual_path = std::path::PathBuf::from(std::ffi::OsString::from_wide(&actual[..length]));
            match (fs::canonicalize(&image), fs::canonicalize(actual_path)) {
                (Ok(expected), Ok(loaded)) if expected == loaded => 0,
                (Ok(_), Ok(_)) => 97,
                _ => 98,
            }
        };
        FreeLibrary(module);
        result
    }
}

// Diagnostic only. Create and release a context for one fixed embedded
// resource. Never activate it or change any token, ACL or loader policy.
fn probe_activation_context(resource: usize) -> i32 {
    let Some(internal) = staged_internal() else { return 93; };
    let path = internal.join("python313.dll");
    create_diagnostic_context(&path, Some(resource))
}

// Same manifest bytes as the embedded resource, staged only by the hosted
// diagnostic. The context is created and released without activation.
fn probe_external_activation_context(name: &str) -> i32 {
    if !matches!(name, "omnix-lpac-original.manifest" | "omnix-lpac-no-controls.manifest" |
        "omnix-lpac-minimal.manifest") { return 92; }
    let Some(internal) = staged_internal() else { return 93; };
    let path = internal.join(name);
    create_diagnostic_context(&path, None)
}

fn create_diagnostic_context(path: &std::path::Path, resource: Option<usize>) -> i32 {
    create_diagnostic_context_in_directory(path, resource, false)
}

fn create_diagnostic_context_in_directory(path: &std::path::Path, resource: Option<usize>,
                                          explicit_directory: bool) -> i32 {
    let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
    let Some(parent) = path.parent() else { return 75; };
    let directory: Vec<u16> = parent.as_os_str().encode_wide().chain(Some(0)).collect();
    let context = ActCtx { size: std::mem::size_of::<ActCtx>() as u32,
        flags: (if resource.is_some() { 8 } else { 0 }) | (if explicit_directory { 4 } else { 0 }),
        source: wide.as_ptr(), architecture: 0, language: 0,
        assembly_directory: if explicit_directory { directory.as_ptr() } else { ptr::null() },
        resource_name: resource.unwrap_or(0) as *const u16,
        application_name: ptr::null(), module: ptr::null_mut() };
    unsafe {
        let handle = CreateActCtxW(&context);
        if handle as isize != -1 { ReleaseActCtx(handle); return 0; }
        match GetLastError() {
            5 => 71, 1812..=1815 => 72, 14001 => 73, 14000..=14100 => 74, _ => 75,
        }
    }
}

// Hosted-only discriminator for the already staged, fixed dependency-free
// manifest. Reading it and constructing a context are separate operations.
// No context is activated and no file permissions are changed.
fn probe_manifest_file_context() -> i32 {
    let Some(internal) = staged_internal() else { return 93; };
    let path = internal.join("omnix-lpac-minimal.manifest");
    let file = match fs::File::open(&path) {
        Ok(file) => file,
        Err(error) if error.raw_os_error() == Some(5) => return 76,
        Err(_) => return 77,
    };
    let mut bytes = Vec::new();
    if file.take(4097).read_to_end(&mut bytes).is_err() || bytes.is_empty() || bytes.len() > 4096 {
        return 78;
    }
    let classify = |code| match code {
        0 => Some(0), 71 => Some(1), 72 => Some(2), 73 => Some(3), 74 => Some(4), 75 => Some(5),
        _ => None,
    };
    let Some(default) = classify(create_diagnostic_context_in_directory(&path, None, false)) else { return 75; };
    let Some(directory) = classify(create_diagnostic_context_in_directory(&path, None, true)) else { return 75; };
    // The host maps these bounded codes to fixed labels. No paths or error text.
    1000 + default * 10 + directory
}

// Hosted diagnostic only. Resolve the exact imported symbols, without invoking
// them. Exit codes identify a bounded index and error class, never raw output.
fn probe_import_symbols() -> i32 {
    let Some(internal) = staged_internal() else { return 93; };
    let Ok(file) = fs::File::open(internal.join("omnix-lpac-import-symbols.txt")) else { return 94; };
    let mut data = String::new();
    if file.take(2_000_001).read_to_string(&mut data).is_err() || data.len() > 2_000_000 { return 95; }
    let mut previous = String::new();
    let mut module: *mut c_void = ptr::null_mut();
    let mut count = 0;
    for (index, line) in data.lines().enumerate() {
        if index >= 16_384 { return 96; }
        let Some((name, symbol)) = line.split_once('|') else { return 96; };
        if name.len() > 80 || !name.to_ascii_lowercase().ends_with(".dll")
            || !name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'.'))
            || symbol.is_empty() || symbol.len() > 512
            || !symbol.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'?' | b'@' | b'$' | b'.' | b'-' | b'#')) {
            return 96;
        }
        if name != previous {
            if !module.is_null() { unsafe { FreeLibrary(module); } }
            let staged = internal.join(name);
            let (path, flags) = if staged.is_file() { (staged, 0x1100) }
                else { (std::path::PathBuf::from(name), 0) };
            let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
            module = unsafe { LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), flags) };
            if module.is_null() { return 0x2000_0000 + index as i32; }
            previous = name.to_owned();
        }
        let owned;
        let address = if let Some(ordinal) = symbol.strip_prefix('#') {
            let Ok(ordinal) = ordinal.parse::<u16>() else { return 96; };
            if ordinal == 0 { return 96; }
            ordinal as usize as *const u8
        } else {
            let Ok(value) = CString::new(symbol) else { return 96; };
            owned = value;
            owned.as_ptr().cast()
        };
        if unsafe { GetProcAddress(module, address) }.is_null() {
            let category = match unsafe { GetLastError() } { 5 => 1, 127 => 0, _ => 2 };
            return 0x1000_0000 + index as i32 * 4 + category;
        }
        count += 1;
    }
    if !module.is_null() { unsafe { FreeLibrary(module); } }
    if count == 0 { 96 } else { 0 }
}

#[link(name = "ntdll")]
extern "system" {
    // Diagnostic only. This thread-local value can distinguish loader NTSTATUS
    // values collapsed into the same Win32 error; it is not a permission grant.
    fn RtlGetLastNtStatus() -> i32;
    fn NtOpenDirectoryObject(handle: *mut *mut c_void, access: u32,
        attributes: *const ObjectAttributes) -> i32;
}

// Fixed, redacted categories for the hosted diagnostic copy loader only.
fn diagnostic_load_error(error: u32) -> i32 {
    match error {
        5 => 80,
        126 => 81,
        1114 => 82,
        14000..=14100 => 84,
        193 => 85,
        87 => 86,
        577 => 87,
        _ => 83,
    }
}

// Hosted diagnostic only. Match PyInstaller 6.22.3's process-local staged
// directory and single LOAD_WITH_ALTERED_SEARCH_PATH call. No Python exports
// are invoked. The fixed target is adjacent to this disposable fixture.
fn probe_pyinstaller_core() -> i32 {
    let Some(internal) = staged_internal() else { return 93; };
    let core = internal.join("python313.dll");
    let directory: Vec<u16> = internal.as_os_str().encode_wide().chain(Some(0)).collect();
    let image: Vec<u16> = core.as_os_str().encode_wide().chain(Some(0)).collect();
    unsafe {
        if SetDllDirectoryW(directory.as_ptr()) == 0 { return 99; }
        let module = LoadLibraryExW(image.as_ptr(), ptr::null_mut(), 0x0008);
        if module.is_null() { return diagnostic_load_error(GetLastError()); }
        // Reject an unexpected already-loaded image rather than treating it as
        // a successful load of the exact staged Python DLL.
        let mut actual = vec![0u16; 32768];
        let length = GetModuleFileNameW(module, actual.as_mut_ptr(), actual.len() as u32) as usize;
        let result = if length == 0 || length >= actual.len() { 98 } else {
            use std::os::windows::ffi::OsStringExt;
            let loaded = std::path::PathBuf::from(std::ffi::OsString::from_wide(&actual[..length]));
            match (fs::canonicalize(core), fs::canonicalize(loaded)) {
                (Ok(expected), Ok(found)) if expected == found => 0,
                (Ok(_), Ok(_)) => 97,
                _ => 98,
            }
        };
        FreeLibrary(module);
        result
    }
}

// Fixed synthetic fixture only. Obtain handles to test access rights without
// changing, deleting or writing any file, including when the policy is wrong.
fn immutable_runtime_access(expect_denial: bool) -> i32 {
    let Ok(executable) = env::current_exe() else { return 96; };
    let Some(root) = executable.parent() else { return 96; };
    let marker = root.join("_internal").join("omnix-lpac-immutable-fixture.txt");
    if fs::File::open(&executable).is_err() || fs::File::open(&marker).is_err() { return 97; }
    // The executable is mapped while running, so write-open may be denied by
    // image sharing even to the host. Check its DACL before launch instead.
    for path in [&marker] {
        for access in [0x0002, 0x0004, 0x0010, 0x0100, 0x10000, 0x40000, 0x80000] {
            let result = fs::OpenOptions::new().access_mode(access).open(path);
            match result {
                Err(error) if expect_denial && error.raw_os_error() == Some(5) => {}
                Ok(_) if !expect_denial => {}
                _ => return 98,
            }
        }
    }
    for access in [0x0002, 0x0004, 0x0040, 0x0100, 0x10000, 0x40000, 0x80000] {
        let result = fs::OpenOptions::new().access_mode(access).custom_flags(0x02000000).open(root);
        match result {
            Err(error) if expect_denial && error.raw_os_error() == Some(5) => {}
            Ok(_) if !expect_denial => {}
            _ => return 99,
        }
    }
    0
}

fn run() -> i32 {
    let args: Vec<String> = env::args().collect();
    if args.len() != 3 { return 90; }
    match args[1].as_str() {
        "runtime-load-pyinstaller-core" if args[2] == "python313.dll" => probe_pyinstaller_core(),
        "runtime-winsock-startup" if args[2] == "v11" => winsock_startup_only(0x0101),
        "runtime-winsock-startup" if args[2] == "v22" => winsock_startup_only(0x0202),
        "runtime-immutable-control" if args[2] == "synthetic" => immutable_runtime_access(false),
        "runtime-immutable-probe" if args[2] == "synthetic" => immutable_runtime_access(true),
        "runtime-actctx-1" if args[2] == "python313.dll" => probe_activation_context(1),
        "runtime-actctx-2" if args[2] == "python313.dll" => probe_activation_context(2),
        "runtime-actctx-3" if args[2] == "python313.dll" => probe_activation_context(3),
        "runtime-actctx-external" => probe_external_activation_context(&args[2]),
        "runtime-actctx-file-control" if args[2] == "minimal" => probe_manifest_file_context(),
        "runtime-probe-symbols" if args[2] == "python313.dll" => probe_import_symbols(),
        "runtime-load-staged-vcruntime" if args[2] == "vcruntime140.dll" => probe_staged_runtime("vcruntime140.dll"),
        "runtime-load-staged-dependency" if matches!(args[2].as_str(),
            "libffi-8.dll" | "python313.dll" | "vcruntime140.dll" | "vcruntime140_1.dll") =>
            probe_staged_runtime(&args[2]),
        "runtime-load-socket-dependency" => {
            // Hosted-only fixed dependency names. No caller-selected path or
            // search directory is accepted, and no Python initializer is run.
            let api_set = matches!(args[2].as_str(),
                "api-ms-win-crt-conio-l1-1-0.dll" | "api-ms-win-crt-convert-l1-1-0.dll" |
                "api-ms-win-crt-environment-l1-1-0.dll" | "api-ms-win-crt-filesystem-l1-1-0.dll" |
                "api-ms-win-crt-heap-l1-1-0.dll" | "api-ms-win-crt-locale-l1-1-0.dll" |
                "api-ms-win-crt-math-l1-1-0.dll" | "api-ms-win-crt-multibyte-l1-1-0.dll" |
                "api-ms-win-crt-process-l1-1-0.dll" | "api-ms-win-crt-runtime-l1-1-0.dll" |
                "api-ms-win-crt-stdio-l1-1-0.dll" | "api-ms-win-crt-string-l1-1-0.dll" |
                "api-ms-win-crt-time-l1-1-0.dll" | "api-ms-win-crt-utility-l1-1-0.dll");
            if api_set {
                // API-set contracts are resolved by name through System32.
                let name: Vec<u16> = args[2].encode_utf16().chain(Some(0)).collect();
                unsafe {
                    let module = LoadLibraryExW(name.as_ptr(), ptr::null_mut(), 0x0800);
                    if !module.is_null() { FreeLibrary(module); return 0; }
                    let error = GetLastError();
                    return if error == 127 { 88 } else { diagnostic_load_error(error) };
                }
            }
            let (root, name, flags) = match args[2].as_str() {
                "python313.dll" | "vcruntime140.dll" | "vcruntime140_1.dll" => {
                    let Some(internal) = staged_internal() else { return 93; };
                    (internal, args[2].as_str(), 0x1100)
                }
                "kernel32.dll" | "kernelbase.dll" | "ntdll.dll" | "ws2_32.dll" | "ucrtbase.dll" |
                "advapi32.dll" | "bcrypt.dll" | "crypt32.dll" | "msvcrt.dll" => {
                    let Ok(root) = env::var("SystemRoot") else { return 93; };
                    (std::path::Path::new(&root).join("System32"), args[2].as_str(), 0x0800)
                }
                _ => return 92,
            };
            let image: Vec<u16> = root.join(name).as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let module = LoadLibraryExW(image.as_ptr(), ptr::null_mut(), flags);
                if !module.is_null() { FreeLibrary(module); return 0; }
                let error = GetLastError();
                if error == 127 { 88 } else { diagnostic_load_error(error) }
            }
        }
        "runtime-load-socket-after-core" | "runtime-load-ctypes-after-core"
            if (args[1] == "runtime-load-socket-after-core" && args[2] == "_socket.pyd") ||
               (args[1] == "runtime-load-ctypes-after-core" && args[2] == "_ctypes.pyd") => {
            // Hosted-only comparison. Keep the exact staged Python DLL loaded
            // while resolving the fixed extension, without calling PyInit.
            let Some(internal) = staged_internal() else { return 93; };
            let core: Vec<u16> = internal.join("python313.dll").as_os_str().encode_wide().chain(Some(0)).collect();
            let extension: Vec<u16> = internal.join(&args[2]).as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let loaded_core = LoadLibraryExW(core.as_ptr(), ptr::null_mut(), 0x1100);
                if loaded_core.is_null() {
                    let error = GetLastError();
                    return 100 + if error == 127 { 88 } else { diagnostic_load_error(error) };
                }
                let loaded_extension = LoadLibraryExW(extension.as_ptr(), ptr::null_mut(), 0x1100);
                let result = if loaded_extension.is_null() {
                    let error = GetLastError();
                    if error == 127 { 88 } else { diagnostic_load_error(error) }
                } else { FreeLibrary(loaded_extension); 0 };
                FreeLibrary(loaded_core);
                result
            }
        }
        "runtime-load-socket-manifest-control" | "runtime-load-ctypes-manifest-control" => {
            // Hosted-only fixed copies. The caller supplies no image path and
            // neither Python's module initializer nor product code is invoked.
            let name = match (args[1].as_str(), args[2].as_str()) {
                ("runtime-load-socket-manifest-control", "control") => "omnix-lpac-socket-control.pyd",
                ("runtime-load-socket-manifest-control", "removed") => "omnix-lpac-socket-no-manifest.pyd",
                ("runtime-load-ctypes-manifest-control", "control") => "omnix-lpac-ctypes-control.pyd",
                ("runtime-load-ctypes-manifest-control", "removed") => "omnix-lpac-ctypes-no-manifest.pyd",
                _ => return 92,
            };
            let Some(internal) = staged_internal() else { return 93; };
            let core: Vec<u16> = internal.join("python313.dll").as_os_str().encode_wide().chain(Some(0)).collect();
            let extension: Vec<u16> = internal.join(name).as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let loaded_core = LoadLibraryExW(core.as_ptr(), ptr::null_mut(), 0x1100);
                if loaded_core.is_null() {
                    let error = GetLastError();
                    return 100 + if error == 127 { 88 } else { diagnostic_load_error(error) };
                }
                let loaded_extension = LoadLibraryExW(extension.as_ptr(), ptr::null_mut(), 0x1100);
                let result = if loaded_extension.is_null() {
                    let error = GetLastError();
                    if error == 127 { 88 } else { diagnostic_load_error(error) }
                } else { FreeLibrary(loaded_extension); 0 };
                FreeLibrary(loaded_core);
                result
            }
        }
        "runtime-load-socket-extension" => {
            // Hosted diagnostic only. Resolve one fixed packaged extension
            // using CPython's scoped DLL search flags. Never call PyInit.
            if args[2] != "_socket.pyd" { return 92; }
            let Some(internal) = staged_internal() else { return 93; };
            let image = internal.join("_socket.pyd");
            let wide: Vec<u16> = image.as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let module = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x1100);
                if !module.is_null() { FreeLibrary(module); return 0; }
                let error = GetLastError();
                if error == 127 { 88 } else { diagnostic_load_error(error) }
            }
        }
        "runtime-load-diagnostic-copy" => {
            // Only fixed disposable CI comparison images are accepted. Their
            // exported Python functions are never called.
            if !matches!(args[2].as_str(), "omnix-python-control.dll" | "omnix-python-no-entry.dll" |
                "omnix-python-no-manifest.dll" | "omnix-python-no-common-controls.dll" |
                "omnix-python-no-trust.dll" | "omnix-python-no-compat.dll" |
                "omnix-python-no-settings.dll" | "omnix-python-no-trust-compat.dll" |
                "omnix-python-no-trust-settings.dll" | "omnix-python-no-compat-settings.dll" |
                "omnix-python-minimal.dll") {
                return 92;
            }
            let Some(internal) = staged_internal() else { return 93; };
            let image = internal.join(&args[2]);
            let wide: Vec<u16> = image.as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let module = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x1100);
                if !module.is_null() { FreeLibrary(module); return 0; }
                diagnostic_load_error(GetLastError())
            }
        }
        "write" => fs::write(&args[2], b"fixture-ran").map(|_| 0).unwrap_or(21),
        "read" => fs::read(&args[2]).map(|bytes| if bytes.is_empty() { 91 } else { 0 }).unwrap_or(20),
        "read-bundle" => {
            let Ok(root) = env::var("LOCALAPPDATA") else { return 93; };
            if !std::path::Path::new(&root).is_dir() { return 94; }
            if !std::path::Path::new(&root).join("_internal").is_dir() { return 95; }
            let path = std::path::Path::new(&root).join("_internal").join("fixture-data.txt");
            fs::read(path).map(|bytes| if bytes.is_empty() { 91 } else { 0 })
                .unwrap_or_else(|error| match error.raw_os_error() {
                    Some(2) => 22, Some(3) => 23, Some(5) => 25, _ => 20,
                })
        }
        "runtime-execute-bundle" => {
            // Diagnose the exact staged runtime DLL's file execute right.
            // This does not load or run the DLL, alter its ACL, or grant access.
            if args[2] != "python313.dll" { return 92; }
            let Some(internal) = staged_internal() else { return 93; };
            let runtime = internal.join(&args[2]);
            if fs::File::open(&runtime).is_err() { return 20; }
            match fs::OpenOptions::new().access_mode(0x20).open(&runtime) { // FILE_EXECUTE
                Ok(_) => 0,
                Err(error) if error.raw_os_error() == Some(5) => 25,
                Err(_) => 26,
            }
        }
        "runtime-current-directory" => {
            // A loader may fail before any DLL file request if its current
            // directory cannot be opened. Re-open the exact inherited CWD;
            // never change it to a broader host path.
            if args[2] != "python313.dll" { return 92; }
            let Ok(directory) = env::current_dir() else { return 70; };
            let wide: Vec<u16> = directory.as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                if SetCurrentDirectoryW(wide.as_ptr()) != 0 { 0 }
                else if GetLastError() == 5 { 71 } else { 72 }
            }
        }
        "runtime-known-dlls" => {
            // Query/traverse access to the fixed OS object directory used by
            // the loader's KnownDLLs path. This is read-only and does not open
            // or enumerate any named object or change the LPAC token.
            if args[2] != "python313.dll" { return 92; }
            let name: Vec<u16> = "\\KnownDlls".encode_utf16().collect();
            let unicode = UnicodeString {
                length: (name.len() * 2) as u16,
                maximum_length: (name.len() * 2) as u16,
                buffer: name.as_ptr(),
            };
            let attributes = ObjectAttributes {
                length: std::mem::size_of::<ObjectAttributes>() as u32,
                root_directory: ptr::null_mut(), object_name: &unicode,
                attributes: 0x40, security_descriptor: ptr::null_mut(),
                security_quality_of_service: ptr::null_mut(),
            };
            let mut handle = ptr::null_mut();
            let status = unsafe { NtOpenDirectoryObject(&mut handle, 0x0003, &attributes) };
            if status >= 0 {
                unsafe { CloseHandle(handle); }
                0
            } else if status == -1073741790 { // STATUS_ACCESS_DENIED 0xC0000022
                73
            } else { 74 }
        }
        "runtime-load-bundle" => {
            // Compare ordinary loader resolution with a scoped dependency
            // search on the exact staged Python DLL. This runs only in the
            // disposable LPAC diagnostic worker and grants no capability.
            if args[2] != "python313.dll" { return 92; }
            let Some(internal) = staged_internal() else { return 93; };
            let runtime = internal.join(&args[2]);
            if fs::File::open(&runtime).is_err() { return 20; }
            if fs::OpenOptions::new().access_mode(0x20).open(&runtime).is_err() { return 25; }
            let wide: Vec<u16> = runtime.as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                // Map the image without its imports or entry point first. If
                // this fails, the blocker is the primary image mapping rather
                // than a transitive DLL or Python initialisation side effect.
                // DONT_RESOLVE_DLL_REFERENCES is diagnostic only: it must never
                // be used to run the product worker.
                let mapped = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x0001);
                if mapped.is_null() { return if GetLastError() == 5 { 27 } else { 28 }; }
                FreeLibrary(mapped);
                let ordinary = LoadLibraryW(wide.as_ptr());
                if !ordinary.is_null() { FreeLibrary(ordinary); return 0; }
                let ordinary_error = GetLastError();
                // Microsoft documents 0x100 as DLL_LOAD_DIR and 0x1000 as
                // DEFAULT_DIRS. The exact DLL directory is used only for its
                // dependencies; no global DLL search policy is changed.
                let scoped = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x1100);
                if !scoped.is_null() {
                    FreeLibrary(scoped);
                    return if ordinary_error == 5 { 31 } else { 32 };
                }
                match (ordinary_error, GetLastError()) {
                    (5, 5) => 33,
                    (5, 126) => 34,
                    (5, 1114) => 35,
                    (126, 126) => 36,
                    _ => 37,
                }
            }
        }
        "runtime-load-control" => {
            // A disposable DLL in the same staged _internal folder separates
            // a general loader restriction from a Python-image-specific one.
            if args[2] != "omnix-lpac-loader-control.dll" { return 92; }
            let Some(internal) = staged_internal() else { return 93; };
            let path = internal.join(&args[2]);
            let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let module = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x1100);
                if module.is_null() {
                    return match GetLastError() {
                        5 => 80, 126 => 81, 1114 => 82, _ => 83,
                    };
                }
                FreeLibrary(module);
            }
            0
        }
        "runtime-last-status" => {
            // Re-run the exact staged Python DLL load once and capture the
            // native status immediately. No path, module data or worker output
            // is returned to the parent; the process exit code carries only
            // a numeric NTSTATUS. A zero status after failure is inconclusive.
            if args[2] != "python313.dll" { return 92; }
            let Some(internal) = staged_internal() else { return 93; };
            let runtime = internal.join(&args[2]);
            let wide: Vec<u16> = runtime.as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let module = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x1100);
                if !module.is_null() { FreeLibrary(module); return 0; }
                let status = RtlGetLastNtStatus();
                if status < 0 { status } else { 96 }
            }
        }
        "runtime-search-bundle" => {
            // Test two documented per-call loader strategies on the exact
            // staged Python image. The first is narrower than DEFAULT_DIRS:
            // only the DLL's directory and System32. Neither call changes a
            // process-wide search path, ACL, LPAC capability or child policy.
            if args[2] != "python313.dll" { return 92; }
            let Some(internal) = staged_internal() else { return 93; };
            let runtime = internal.join(&args[2]);
            let wide: Vec<u16> = runtime.as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let narrow = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x0900);
                if !narrow.is_null() { FreeLibrary(narrow); return 0; }
                let narrow_error = GetLastError();
                // This alternate strategy is scoped to this LoadLibraryExW
                // call; it does not set a persistent DLL search directory.
                let altered = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x0008);
                if !altered.is_null() {
                    FreeLibrary(altered);
                    return if narrow_error == 5 { 61 } else { 62 };
                }
                match (narrow_error, GetLastError()) {
                    (5, 5) => 63,
                    (5, 126) => 64,
                    _ => 65,
                }
            }
        }
        "runtime-probe-imports" => {
            // Names come from the bounded import table of the exact packaged
            // Python DLL. One staged LPAC process checks its direct imports;
            // only the first failing index is returned, never a path or log.
            let names: Vec<&str> = args[2].split(',').collect();
            if names.is_empty() || names.len() > 32 || names.iter().any(|name| {
                name.len() < 5 || name.len() > 80 || !name.to_ascii_lowercase().ends_with(".dll")
                    || !name.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'-' | b'.'))
            }) { return 92; }
            let Some(internal) = staged_internal() else { return 93; };
            let mut imported = Vec::with_capacity(names.len());
            for (index, name) in names.iter().enumerate() {
                let staged = internal.join(name);
                let (path, flags) = if staged.is_file() { (staged, 0x1100) }
                    else { (std::path::PathBuf::from(*name), 0) };
                let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
                unsafe {
                    let module = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), flags);
                    if module.is_null() {
                        return match GetLastError() {
                            5 => 100 + index as i32,
                            126 => 150 + index as i32,
                            1114 => 200 + index as i32,
                            _ => 250 + index as i32,
                        };
                    }
                    imported.push(module);
                }
            }
            // Retain the direct imports while loading the primary image. A
            // success here isolates search/activation ordering; a failure
            // leaves resource access or Python DLL initialisation unresolved.
            let runtime = internal.join("python313.dll");
            let wide: Vec<u16> = runtime.as_os_str().encode_wide().chain(Some(0)).collect();
            unsafe {
                let primary = LoadLibraryExW(wide.as_ptr(), ptr::null_mut(), 0x1100);
                let result = if primary.is_null() { match GetLastError() {
                    5 => 300, 126 => 301, 1114 => 302, _ => 303,
                }} else { FreeLibrary(primary); 0 };
                for module in imported.into_iter().rev() { FreeLibrary(module); }
                result
            }
        }
        "loopback" => {
            let Ok(port) = args[2].parse::<u16>() else { return 92; };
            local_loopback(port)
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
        "dpapi" => decrypt_dpapi(&args[2]),
        "dpapi-bundle" => {
            let Ok(root) = env::var("LOCALAPPDATA") else { return 93; };
            let ciphertext = std::path::Path::new(&root).join("_internal").join("synthetic.dpapi");
            decrypt_dpapi(&ciphertext.to_string_lossy())
        }
        _ => 92,
    }
}

fn main() { process::exit(run()); }

#[cfg(test)]
mod tests {
    use super::diagnostic_load_error;

    #[test]
    fn loader_errors_are_bounded_and_distinguishable() {
        for (error, category) in [(5, 80), (126, 81), (1114, 82), (14001, 84),
            (14100, 84), (193, 85), (87, 86), (577, 87), (0, 83), (14101, 83)] {
            assert_eq!(diagnostic_load_error(error), category);
        }
    }
}
