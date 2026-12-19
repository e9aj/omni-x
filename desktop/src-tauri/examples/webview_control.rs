#![cfg_attr(windows, windows_subsystem = "windows")]

// Hosted diagnostic only. This example is never included in the product bundle.
use std::io::Write;
use std::time::Instant;
use tauri::Manager;

#[tauri::command]
fn control_document_ready() {
    println!("control_dom_ready=true");
    let _ = std::io::stdout().flush();
}

fn log_page_load(event: tauri::webview::PageLoadEvent) {
    let marker = match event {
        tauri::webview::PageLoadEvent::Started => "control_page_started=true",
        tauri::webview::PageLoadEvent::Finished => "control_page_finished=true",
    };
    println!("{marker}");
    let _ = std::io::stdout().flush();
}

// Separate hosted experiment. Both modes use the same ordinary Tauri builder
// and page. The background mode lets the native event loop resume during build.
fn thread_comparison(threaded: bool) {
    use std::sync::atomic::{AtomicBool, Ordering};
    static BUILT: AtomicBool = AtomicBool::new(false);
    static READY: AtomicBool = AtomicBool::new(false);
    static SHOW_QUEUED: AtomicBool = AtomicBool::new(false);

    fn show_when_ready(app: tauri::AppHandle) {
        if !BUILT.load(Ordering::SeqCst)
            || !READY.load(Ordering::SeqCst)
            || SHOW_QUEUED.swap(true, Ordering::SeqCst)
        {
            return;
        }
        let handle = app.clone();
        if app
            .run_on_main_thread(move || match handle.get_webview_window("main") {
                Some(window) if window.show().is_ok() => {}
                _ => handle.exit(1),
            })
            .is_err()
        {
            app.exit(1);
        }
    }

    fn build(app: tauri::AppHandle, launched: Instant) -> Result<(), Box<dyn std::error::Error>> {
        let started = Instant::now();
        tauri::WebviewWindowBuilder::from_config(&app, &app.config().app.windows[0])?
            .visible(false)
            .build()?;
        println!(
            "control_builder_start_ms={} control_builder_duration_ms={}",
            started.duration_since(launched).as_millis(),
            started.elapsed().as_millis()
        );
        std::io::stdout().flush()?;
        BUILT.store(true, Ordering::SeqCst);
        show_when_ready(app);
        Ok(())
    }

    assert_eq!(
        std::env::var("RUNNER_ENVIRONMENT").as_deref(),
        Ok("github-hosted")
    );
    let root = std::path::PathBuf::from(std::env::var("RUNNER_TEMP").expect("runner directory"));
    let data = std::path::PathBuf::from(
        std::env::var("WEBVIEW2_USER_DATA_FOLDER").expect("control data directory"),
    );
    let parent = data
        .parent()
        .expect("control data parent")
        .canonicalize()
        .expect("control data parent");
    assert!(parent.starts_with(root.canonicalize().expect("runner directory")));
    let launched = Instant::now();
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![control_document_ready])
        .on_page_load(|_, payload| log_page_load(payload.event()))
        .setup(move |app| {
            let handle = app.handle().clone();
            if threaded {
                std::thread::spawn(move || {
                    if build(handle.clone(), launched).is_err() {
                        handle.exit(1);
                    }
                });
            } else {
                build(handle, launched)?;
            }
            Ok(())
        })
        .build(tauri::generate_context!("webview-control/tauri.conf.json"))
        .expect("could not build WebView control")
        .run(|app, event| {
            if let tauri::RunEvent::Ready = event {
                READY.store(true, Ordering::SeqCst);
                show_when_ready(app.clone());
            }
        });
}

#[cfg(windows)]
mod phases {
    use std::{path::Path, sync::mpsc, time::Instant};
    use webview2_com::{
        CoreWebView2EnvironmentOptions, CreateCoreWebView2EnvironmentCompletedHandler,
        Microsoft::Web::WebView2::Win32::*,
    };
    use windows::{
        core::{Error, HSTRING, PCWSTR},
        Win32::{
            Foundation::E_POINTER,
            Globalization::{
                GetUserDefaultUILanguage, LCIDToLocaleName, LOCALE_ALLOW_NEUTRAL_NAMES,
                MAX_LOCALE_NAME,
            },
            System::Com::{CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED},
        },
    };

    struct Apartment;
    impl Drop for Apartment {
        fn drop(&mut self) {
            // Balanced with the successful initialization on this UI thread.
            unsafe { CoUninitialize() };
        }
    }

    pub fn build(app: &tauri::App) -> Result<(), Box<dyn std::error::Error>> {
        if std::env::var("RUNNER_ENVIRONMENT").as_deref() != Ok("github-hosted") {
            return Err("hosted diagnostic only".into());
        }
        let root = std::env::var("RUNNER_TEMP")?;
        let udf = std::env::var("WEBVIEW2_USER_DATA_FOLDER")?;
        let parent = Path::new(&udf)
            .parent()
            .ok_or("missing control directory")?
            .canonicalize()?;
        if !parent.starts_with(Path::new(&root).canonicalize()?) {
            return Err("control data directory is outside the runner temporary directory".into());
        }
        let started = Instant::now();
        // WebView2 requires an STA. Wry normally initialises it inside its
        // window constructor, which is later than this hosted-only probe.
        unsafe { CoInitializeEx(None, COINIT_APARTMENTTHREADED).ok()? };
        let _apartment = Apartment;
        let options = CoreWebView2EnvironmentOptions::default();
        unsafe {
            // Match the pinned Wry default options used by the ordinary control.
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
        let (sender, receiver) = mpsc::channel();
        let handler = CreateCoreWebView2EnvironmentCompletedHandler::create(Box::new(
            move |result, environment| {
                let result =
                    result.and_then(|()| environment.ok_or_else(|| Error::from_hresult(E_POINTER)));
                let _ = sender.send(result);
                Ok(())
            },
        ));
        let data = HSTRING::from(udf);
        unsafe {
            CreateCoreWebView2EnvironmentWithOptions(
                PCWSTR::null(),
                &data,
                &ICoreWebView2EnvironmentOptions::from(options),
                &handler,
            )?;
        }
        // Same UI message pump used by Wry. The hosted outer probe imposes
        // the existing 90-second deadline and cleans up only its owned process.
        let environment: ICoreWebView2Environment = webview2_com::wait_with_pump(receiver)??;
        let environment_done = Instant::now();
        tauri::WebviewWindowBuilder::from_config(app.handle(), &app.config().app.windows[0])?
            .with_environment(environment)
            .visible(false)
            .build()?;
        let finished = Instant::now();
        println!(
            "control_environment_ms={} post_environment_builder_ms={}",
            environment_done.duration_since(started).as_millis(),
            finished.duration_since(environment_done).as_millis(),
        );
        Ok(())
    }
}

fn main() {
    if let Some(mode) = std::env::args().nth(1) {
        match mode.as_str() {
            "--compare-build-inline" => return thread_comparison(false),
            "--compare-build-background" => return thread_comparison(true),
            _ => panic!("unknown control mode"),
        }
    }
    let launched = Instant::now();
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![control_document_ready])
        .on_page_load(|_, payload| log_page_load(payload.event()))
        .setup(move |app| {
            let started = Instant::now();
            #[cfg(windows)]
            phases::build(app)?;
            #[cfg(not(windows))]
            tauri::WebviewWindowBuilder::from_config(app.handle(), &app.config().app.windows[0])?
                .visible(false)
                .build()?;
            println!(
                "control_builder_start_ms={} control_builder_duration_ms={}",
                started.duration_since(launched).as_millis(),
                started.elapsed().as_millis()
            );
            std::io::stdout().flush()?;
            Ok(())
        })
        .build(tauri::generate_context!("webview-control/tauri.conf.json"))
        .expect("could not build WebView control")
        .run(|app, event| {
            if let tauri::RunEvent::Ready = event {
                let handle = app.clone();
                if app
                    .run_on_main_thread(move || match handle.get_webview_window("main") {
                        Some(window) if window.show().is_ok() => {}
                        _ => handle.exit(1),
                    })
                    .is_err()
                {
                    app.exit(1);
                }
            }
        });
}
