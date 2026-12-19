"""The hosted control must embed its own page, not the product's Tauri config."""
import json
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TAURI = ROOT / "desktop" / "src-tauri"


class ControlPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "textarea" and attributes.get("aria-label") == "WebView control input":
            self.inputs.append(attributes)


def test_control_context_uses_a_separate_canonical_tauri_configuration():
    config_path = TAURI / "webview-control" / "tauri.conf.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    source = (TAURI / "examples" / "webview_control.rs").read_text(encoding="utf-8")
    assert source.count('generate_context!("webview-control/tauri.conf.json")') == 2
    assert config["identifier"] != json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))["identifier"]
    assert not config["bundle"]["active"]
    assets = (config_path.parent / config["build"]["frontendDist"]).resolve()
    assert assets == (ROOT / "desktop" / "webview-control").resolve()
    assert all((config_path.parent / icon).is_file() for icon in config["bundle"]["icon"])
    page = ControlPage()
    page.feed((assets / "index.html").read_text(encoding="utf-8"))
    assert len(page.inputs) == 1
    assert "disabled" not in page.inputs[0] and "hidden" not in page.inputs[0]
