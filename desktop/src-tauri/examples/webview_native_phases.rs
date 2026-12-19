// Hosted-only diagnostic. No product window, navigation, or user input.
#![cfg_attr(windows, windows_subsystem = "windows")]

#[cfg(windows)]
mod native {
    use std::{io::Write, path::Path, ptr::null_mut, sync::mpsc, time::Instant};
    use webview2_com::{
        CoreWebView2EnvironmentOptions, CreateCoreWebView2ControllerCompletedHandler,
        CreateCoreWebView2EnvironmentCompletedHandler, Microsoft::Web::WebView2::Win32::*,
    };
    use windows::{
        core::{Error, Interface, HSTRING, PCWSTR},
        Win32::{
            Foundation::{E_POINTER, HWND},
            Globalization::{
                GetUserDefaultUILanguage, LCIDToLocaleName, LOCALE_ALLOW_NEUTRAL_NAMES,
                MAX_LOCALE_NAME,
            },
            System::Com::{CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED},
        },
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DestroyWindow, WS_OVERLAPPEDWINDOW,
    };

    struct Apartment;
    impl Drop for Apartment {
        fn drop(&mut self) {
            unsafe { CoUninitialize() }
        }
    }
    struct Window(*mut std::ffi::c_void);
    impl Drop for Window {
        fn drop(&mut self) {
            unsafe { DestroyWindow(self.0) };
        }
    }

    pub fn run() -> Result<(), Box<dyn std::error::Error>> {
        if std::env::var("GITHUB_ACTIONS").as_deref() != Ok("true")
            || std::env::var("RUNNER_ENVIRONMENT").as_deref() != Ok("github-hosted")
            || std::env::var("OMNIX_WEBVIEW_PHASE_CONTROL").as_deref() != Ok("1")
        {
            return Err("hosted diagnostic required".into());
        }
        let root = Path::new(&std::env::var("RUNNER_TEMP")?).canonicalize()?;
        let udf = std::env::var("WEBVIEW2_USER_DATA_FOLDER")?;
        let path = Path::new(&udf);
        let parent = path
            .parent()
            .ok_or("missing control parent")?
            .canonicalize()?;
        let name = parent
            .file_name()
            .and_then(|value| value.to_str())
            .ok_or("invalid control parent")?;
        let id = name
            .strip_prefix("omnix-webview-phase-")
            .ok_or("invalid control parent")?;
        if parent.parent() != Some(root.as_path())
            || id.len() != 32
            || !id.bytes().all(|b| b.is_ascii_hexdigit())
            || !path.file_name().and_then(|v| v.to_str()).is_some_and(|v| {
                v.starts_with("udf-")
                    && v[4..].bytes().all(|b| b.is_ascii_digit() || b == b'-')
                    && v.len() > 4
            })
        {
            return Err("invalid control data directory".into());
        }
        let start = Instant::now();
        unsafe { CoInitializeEx(None, COINIT_APARTMENTTHREADED).ok()? };
        let _apartment = Apartment;
        let options = CoreWebView2EnvironmentOptions::default();
        unsafe {
            // Match the existing Wry control's default environment options.
            options.set_additional_browser_arguments(
                "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection".into(),
            );
            let mut language = [0; MAX_LOCALE_NAME as usize];
            LCIDToLocaleName(
                GetUserDefaultUILanguage() as u32,
                Some(&mut language),
                LOCALE_ALLOW_NEUTRAL_NAMES,
            );
            options.set_language(String::from_utf16_lossy(&language));
            options.set_scroll_bar_style(COREWEBVIEW2_SCROLLBAR_STYLE_DEFAULT);
        }
        let prepared = Instant::now();
        let (sender, receiver) = mpsc::channel();
        let handler = CreateCoreWebView2EnvironmentCompletedHandler::create(Box::new(
            move |result, environment| {
                let result =
                    result.and_then(|()| environment.ok_or_else(|| Error::from_hresult(E_POINTER)));
                let _ = sender.send(result);
                Ok(())
            },
        ));
        unsafe {
            CreateCoreWebView2EnvironmentWithOptions(
                PCWSTR::null(),
                &HSTRING::from(udf),
                &ICoreWebView2EnvironmentOptions::from(options),
                &handler,
            )?;
        }
        let environment: ICoreWebView2Environment = webview2_com::wait_with_pump(receiver)??;
        let environment_done = Instant::now();
        let class: Vec<u16> = "STATIC".encode_utf16().chain(Some(0)).collect();
        let title: Vec<u16> = "OMNI-X WebView phase control"
            .encode_utf16()
            .chain(Some(0))
            .collect();
        let hwnd = unsafe {
            CreateWindowExW(
                0,
                class.as_ptr(),
                title.as_ptr(),
                WS_OVERLAPPEDWINDOW,
                0,
                0,
                1600,
                900,
                null_mut(),
                null_mut(),
                null_mut(),
                std::ptr::null(),
            )
        };
        if hwnd.is_null() {
            return Err("control window creation failed".into());
        }
        let _window = Window(hwnd);
        let window_done = Instant::now();
        let (sender, receiver) = mpsc::channel();
        let handler = CreateCoreWebView2ControllerCompletedHandler::create(Box::new(
            move |result, controller| {
                let result =
                    result.and_then(|()| controller.ok_or_else(|| Error::from_hresult(E_POINTER)));
                let _ = sender.send(result);
                Ok(())
            },
        ));
        let parent = HWND(hwnd);
        unsafe {
            // Wry uses the options interface when the installed runtime supports it.
            match environment.cast::<ICoreWebView2Environment10>() {
                Ok(env10) => {
                    let options = env10.CreateCoreWebView2ControllerOptions()?;
                    options.SetIsInPrivateModeEnabled(false)?;
                    env10.CreateCoreWebView2ControllerWithOptions(parent, &options, &handler)?;
                }
                Err(_) => environment.CreateCoreWebView2Controller(parent, &handler)?,
            }
        }
        let controller: ICoreWebView2Controller = webview2_com::wait_with_pump(receiver)??;
        let controller_done = Instant::now();
        unsafe { controller.Close()? };
        let elapsed = |a: Instant, b: Instant| b.duration_since(a).as_millis();
        println!("native_phase_prepare_ms={} environment_ms={} window_ms={} controller_ms={} total_ms={}",
            elapsed(start, prepared), elapsed(prepared, environment_done), elapsed(environment_done, window_done),
            elapsed(window_done, controller_done), elapsed(start, controller_done));
        std::io::stdout().flush()?;
        Ok(())
    }
}

fn main() {
    #[cfg(windows)]
    if native::run().is_err() {
        eprintln!("native WebView phase control failed");
        std::process::exit(1);
    }
    #[cfg(not(windows))]
    std::process::exit(1);
}
