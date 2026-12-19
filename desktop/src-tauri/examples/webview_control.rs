#![cfg_attr(windows, windows_subsystem = "windows")]

// Hosted diagnostic only. This example is never included in the product bundle.
use std::io::Write;
use std::time::Instant;
use tauri::Manager;

fn main() {
    let launched = Instant::now();
    tauri::Builder::default()
        .setup(move |app| {
            let started = Instant::now();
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
        .build(tauri::generate_context!("tauri.webview-control.conf.json"))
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
