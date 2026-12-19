//! Disposable CI-only library for the packaged LPAC loader comparison.
//! No filesystem, network, process, credential, or OMNI-X runtime access.

#[no_mangle]
pub extern "system" fn omnix_lpac_loader_control() -> u32 {
    0x4f4d4e49
}
