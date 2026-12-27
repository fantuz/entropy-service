#!/usr/bin/env python3
"""Real Chromium source/socket lab checks with fake media and local fixtures."""
import argparse
import contextlib
import json
import http.server
from pathlib import Path
import signal
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import urllib.request

from test_stream_browser import assert_layout, number, set_value, wait_paint


def wait_meters(page, **counts):
    page.wait_for_function(r"""counts=>Object.entries(counts).every(([id,count])=>
        Number(document.getElementById(id).textContent.replace(/\D/g,''))===count)""",arg=counts)


class HTTPFixture(http.server.BaseHTTPRequestHandler):
    body=b"HTTP body sample\n"*1024

    def log_message(self,*args):pass

    def do_GET(self):
        if self.path in ["/cors","/redirect","/created"]:
            self.send_response(302 if self.path=="/redirect" else 201 if self.path=="/created" else 200)
            self.send_header("Access-Control-Allow-Origin","*")
            if self.path!="/cors":self.send_header("Location","/cors" if self.path=="/redirect" else "/must-not-follow")
        else:self.send_response(200)
        self.send_header("Content-Type","text/plain");self.end_headers()
        assert self.path!="/must-not-follow","201 Location was followed"
        with contextlib.suppress(BrokenPipeError,ConnectionResetError):self.wfile.write(b"created" if self.path=="/created" else self.body)


def free_port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as connection:
        connection.bind(("127.0.0.1",0))
        return connection.getsockname()[1]


def serve_process(binary, port, log, extra=()):
    # These browser fixtures intentionally exercise the documented legacy
    # same-origin mode; split-listener behavior is covered by GUI/route tests.
    process=subprocess.Popen([str(binary),"-device=/dev/urandom","-require-device=true","-enable-https=false",
                              "-private-http=","-enable-lab=true",f"-http=127.0.0.1:{port}",*extra],
                             stdout=log,stderr=subprocess.STDOUT)
    for _ in range(200):
        if process.poll() is not None:
            raise RuntimeError("test server exited during startup")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/live",timeout=1).close()
            return process
        except OSError:
            time.sleep(.05)
    process.terminate();process.wait(timeout=10)
    raise RuntimeError("test server did not become live")


class BytesHandler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            while True:
                self.request.sendall(bytes(range(256))*256)
                time.sleep(.02)
        except OSError:
            pass


class FixtureTCP(socketserver.ThreadingTCPServer):
    daemon_threads=True
    allow_reuse_address=True


def registration_example_checks(page, dialog):
    """Preparing examples stays local and never silently substitutes a URL."""
    from playwright.sync_api import expect

    field = lambda name: dialog.locator(f'[name="{name}"]')
    choices = dialog.locator("#registration-page-example")
    button = dialog.locator("#registration-use-example")
    caption = dialog.locator("#registration-example")
    presets = choices.locator("option").evaluate_all("options=>options.map(option=>option.value).filter(Boolean)")
    assert len(presets) == 7 and "https://httpbin.org/bytes/4096" in presets, presets
    fetched = []
    def observe_request(request):
        if request.url in presets:
            fetched.append(request.url)
    page.on("request", observe_request)
    try:
        # Exercise every choice in both HTTP forms, then inspect the actual
        # exported draft rather than relying only on the input's display.
        for kind in ("webpage", "http"):
            for index, endpoint in enumerate(presets):
                field("kind").select_option(kind)
                source_id = f"example-{kind}-{index}"
                field("id").fill(source_id)
                choices.select_option(endpoint)
                expect(field("endpoint")).to_have_value(endpoint)
                expect(caption).to_contain_text(endpoint)
                button.click()
                expect(field("endpoint")).to_have_value(endpoint)
                dialog.locator("#registration-submit").click()
                sources = json.loads(dialog.locator("#registration-json").input_value())["sources"]
                assert len(sources) == 1 and sources[0]["endpoint"] == endpoint and sources[0]["kind"] == kind, sources
                expect(choices).to_have_value("")
                dialog.get_by_role("button", name=f"Remove {source_id}", exact=True).click()

        field("kind").select_option("webpage")
        choices.select_option("https://httpbin.org/json")
        field("kind").select_option("websocket")
        expect(choices).to_have_value("")
        expect(choices).to_be_disabled()
        button.click()
        expect(field("endpoint")).to_have_value("ws://127.0.0.1:8081/stream?bytes=4096&refresh=500")
        field("kind").select_option("webpage")
        button.click()
        expect(field("endpoint")).to_have_value("https://example.org/")
        choices.select_option("https://httpbin.org/json")
        dialog.locator("#registration-cancel-edit").click()
        expect(choices).to_have_value("")
        expect(field("endpoint")).to_have_value("")

        # Translate while the form is closed, then reopen the same unfinished
        # form. Translation must not modify option values or selected data.
        choices.select_option("https://httpbin.org/json")
        dialog.locator("#registration-close").click()
        page.locator("select[data-ui-language]").select_option("fr")
        expect(page.locator("html")).to_have_attribute("lang", "fr")
        page.locator("#lab-create-source").click()
        french = json.loads((Path(__file__).resolve().parents[1] / "cmd/entropy-server/web/locales/fr.json").read_text())
        expect(button).to_have_text(french["Use example"])
        expect(choices).to_have_value("https://httpbin.org/json")
        expect(caption).to_contain_text("https://httpbin.org/json")
        button.click()
        expect(field("endpoint")).to_have_value("https://httpbin.org/json")
        dialog.locator("#registration-close").click()
        page.locator("select[data-ui-language]").select_option("en")
        expect(page.locator("html")).to_have_attribute("lang", "en")
        page.locator("#lab-create-source").click()
        expect(button).to_have_text("Use example")
        dialog.locator("#registration-cancel-edit").click()
        assert not fetched, fetched
    finally:
        page.remove_listener("request", observe_request)


def registration_checks(page, artifacts):
    from playwright.sync_api import expect

    page.set_viewport_size({"width":1440,"height":1000})
    page.locator("#lab-create-source").click();dialog=page.locator("#lab-registration")
    registration_example_checks(page, dialog)
    field=lambda name:dialog.locator(f'[name="{name}"]')
    draft=lambda:json.loads(dialog.locator("#registration-json").input_value())["sources"]
    field("id").fill("ws-draft");field("kind").select_option("websocket")
    field("endpoint").fill("http://127.0.0.1:8081/stream");dialog.locator('#registration-submit').click()
    expect(dialog.locator("#registration-status")).to_contain_text("ws://")
    expect(field("endpoint")).to_have_attribute("aria-invalid","true")
    expect(dialog.locator("#registration-error-endpoint")).to_be_visible()
    assert "camera" not in dialog.locator("#registration-status").text_content().lower()
    expect(dialog.locator("#registration-camera-note")).to_be_hidden()
    dialog.locator("#registration-use-example").click()
    expect(field("endpoint")).to_have_value("ws://127.0.0.1:8081/stream?bytes=4096&refresh=500")
    dialog.locator('#registration-submit').click();expect(dialog.locator("#registration-status")).to_contain_text("not active yet")
    expect(dialog.locator("#registration-draft-state")).to_contain_text("Unsaved changes")
    dialog.get_by_role("button",name="Edit ws-draft",exact=True).click()
    field("id").fill("ws-renamed");field("name").fill("My WebSocket");field("max_bytes").fill("16384")
    dialog.locator('#registration-submit').click()
    assert len(draft())==1 and draft()[0]["id"]=="ws-renamed" and draft()[0]["max_bytes"]==16384
    field("id").fill("ws-renamed");dialog.locator("#registration-use-example").click();dialog.locator('#registration-submit').click()
    expect(dialog.locator("#registration-error-id")).to_contain_text("already exists")
    field("id").fill("page");dialog.locator('#registration-submit').click()
    dialog.get_by_role("button",name="Remove page",exact=True).click();assert len(draft())==1
    field("id").fill("peer");field("kind").select_option("entropy-ws");field("endpoint").fill("ws://127.0.0.1:8081/stream")
    dialog.locator('#registration-submit').click();expect(dialog.locator("#registration-status")).to_contain_text("http://127.0.0.1:8081")
    for kind,example in [("onvif","http://192.168.1.100/onvif/device_service"),("udp","127.0.0.1:9002")]:
        field("kind").select_option(kind);expect(dialog.locator("#registration-example")).to_contain_text(example)
    expect(dialog.locator("#registration-camera-note")).to_be_hidden()
    dialog.locator("#registration-close").click()
    # Unsaved registry/form edits survive a cancelled navigation.
    dialogs=[]
    def reject_navigation(event):dialogs.append(event.type);event.dismiss()
    page.once("dialog",reject_navigation);page.locator(".lab-menu a").click()
    assert dialogs==["beforeunload"] and page.url.endswith("api-socket.html")
    page.once("dialog",lambda event:event.accept());page.locator(".lab-menu a").click()
    page.wait_for_url("**/api-sources.html")
    page.locator("#lab-create-source").click();assert draft()==[]

    def delayed_import():
        page.evaluate('''() => {
            const input=document.getElementById('registration-import');
            const data=JSON.stringify({sources:[{id:'obsolete',kind:'http',endpoint:'https://example.org/'}]});
            const file=new File([data],'delayed.json',{type:'application/json'});
            file.text=()=>new Promise(resolve=>window.finishRegistryImport=()=>resolve(data));
            Object.defineProperty(input,'files',{configurable:true,value:[file]});
            input.dispatchEvent(new Event('change',{bubbles:true}));delete input.files;
        }''')

    delayed_import();dialog.locator("#registration-reset").click();page.evaluate("finishRegistryImport()");wait_paint(page)
    assert draft()==[]
    expect(dialog.locator("#registration-status")).to_have_text("New empty configuration.")
    delayed_import()
    camera={"id":"camera","kind":"onvif","endpoint":"http://camera/onvif/device_service","width":160,"height":120,"timeout_ms":5000}
    dialog.locator("#registration-import").set_input_files({"name":"camera.json","mimeType":"application/json","buffer":json.dumps({"sources":[camera]}).encode()})
    expect(dialog.locator("#registration-status")).to_contain_text("Imported 1")
    page.evaluate("finishRegistryImport()");wait_paint(page)
    assert draft()[0]["id"]=="camera" and draft()[0]["max_bytes"]==57600
    dialog.get_by_role("button",name="Edit camera",exact=True).click()
    expect(field("timeout_ms")).to_have_value("5000")
    field("name").fill("Network camera");dialog.locator('#registration-submit').click()
    assert draft()[0]["timeout_ms"]==5000
    with page.expect_download() as downloaded:dialog.locator("#registration-download").click()
    assert json.loads(Path(downloaded.value.path()).read_text())["sources"]==draft()
    expect(dialog.locator("#registration-draft-state")).to_contain_text("No pending changes")
    # Invalid imports preserve the last good draft; the same file can be retried.
    invalid={**camera,"max_bytes":4096}
    for _ in range(2):
        dialog.locator("#registration-import").set_input_files({"name":"bad.json","mimeType":"application/json","buffer":json.dumps({"sources":[invalid]}).encode()})
        expect(dialog.locator("#registration-status")).to_contain_text("RGB frame size")
        assert draft()[0]["name"]=="Network camera"
    dialog.get_by_role("button",name="Edit camera",exact=True).click()
    dialog.locator(".registration-body").evaluate("node=>node.scrollTop=0")
    dialog.screenshot(path=str(artifacts/"registration-desktop.png"))
    page.set_viewport_size({"width":390,"height":844})
    dialog.locator(".registration-body").evaluate("node=>node.scrollTop=node.scrollHeight")
    expect(dialog.locator("#registration-close")).to_be_in_viewport()
    expect(dialog.locator("#registration-download")).to_be_in_viewport()
    assert dialog.evaluate("node=>node.scrollWidth<=node.clientWidth+1")
    dialog.locator(".registration-body").evaluate("node=>node.scrollTop=0")
    dialog.screenshot(path=str(artifacts/"registration-feedback-mobile.png"))
    dialog.locator("#registration-close").click()


def shannon_precision_checks(browser, base):
    from playwright.sync_api import expect

    def render_sample(page, entropy, size):
        # Capture this component update in one browser task. A queued workspace
        # paint can legitimately replace it with the next live or empty sample.
        return page.evaluate("""([entropy, size]) => {
            EntropyShannonAlert.update(entropy, size);
            return {
                state: document.getElementById('entropy-alert-card').dataset.state,
                reading: document.getElementById('entropy').textContent,
                size: document.getElementById('entropy-sample-size').textContent
            };
        }""", [entropy, size])

    paths = ("/api-stream.html", "/api-upload.html", "/api-sources.html", "/api-socket.html")
    for path in paths:
        page = browser.new_page()
        try:
            page.goto(base + path)
            page.wait_for_function("()=>(Boolean(window.EntropyShannonAlert))")
            toggle = page.locator("#entropy-alert-enabled")
            selector = page.locator("#entropy-threshold")
            card = page.locator("#entropy-alert-card")
            expect(toggle).not_to_be_checked()
            expect(selector).to_be_disabled()
            expect(page.locator("#entropy-threshold-settings")).to_be_hidden()
            sample = render_sample(page, 0, 4096)
            assert sample == {"state": "descriptive", "reading": "0.000000",
                              "size": "Estimate from 4,096 bytes"}, (path, sample)
            toggle.check()
            expect(selector).to_have_value("")
            expect(card).not_to_have_attribute("data-state", "alert")
            expect(selector).to_have_attribute("step", "0.000001")
            selector.fill("7.1234567")
            selector.dispatch_event("change")
            expect(selector).to_have_attribute("aria-invalid", "true")
            expect(card).not_to_have_attribute("data-state", "alert")
            expect(page.locator("#entropy-threshold-error")).to_be_visible()
            selector.fill("7.123456")
            selector.dispatch_event("change")
            expect(selector).to_have_value("7.123456")
            expect(selector).to_have_attribute("aria-invalid", "false")
            sample = render_sample(page, 7.1234556, 64)
            assert sample == {"state": "alert", "reading": "7.123456",
                              "size": "Estimate from 64 bytes"}, (path, sample)
            page.reload()
            expect(toggle).to_be_checked()
            expect(selector).to_have_value("7.123456")
            toggle.uncheck()
            page.reload()
            expect(toggle).not_to_be_checked()
            expect(selector).to_have_value("7.123456")
            expect(selector).to_be_disabled()
        finally:
            page.close()

    # Edits propagate between open pages and navigation retains an explicit
    # disable, even when an old-style saved preference still exists.
    context = browser.new_context()
    first = context.new_page()
    second = context.new_page()
    try:
        first.goto(base + paths[0])
        second.goto(base + paths[1])
        first.locator("#entropy-alert-enabled").check()
        first.locator("#entropy-threshold").fill("7.234567")
        first.locator("#entropy-threshold").dispatch_event("change")
        expect(second.locator("#entropy-alert-enabled")).to_be_checked()
        expect(second.locator("#entropy-threshold")).to_have_value("7.234567")
        second.locator("#entropy-alert-enabled").uncheck()
        expect(first.locator("#entropy-alert-enabled")).not_to_be_checked()
        first.evaluate("localStorage.setItem('entropy-service:stream:shannon-threshold:v1', '7.9999')")
        for path in paths[2:]:
            first.goto(base + path)
            expect(first.locator("#entropy-alert-enabled")).not_to_be_checked()
            expect(first.locator("#entropy-threshold")).to_have_value("7.234567")
            expect(first.locator("#entropy-threshold")).to_be_disabled()

        # The real worker reports the selected byte window, rather than the
        # full file size, and even a constant sample stays descriptive by default.
        first.goto(base + "/api-upload.html")
        first.locator("#fileInput").set_input_files({
            "name": "shannon-window.bin", "mimeType": "application/octet-stream",
            "buffer": bytes(8192),
        })
        first.locator("#submit-upload").click()
        expect(first.locator("#entropy")).to_have_text("0.000000")
        expect(first.locator("#entropy-sample-size")).to_have_text("Estimate from 8,192 bytes")
        first.locator("#analysis-size").select_option("4096")
        expect(first.locator("#entropy-sample-size")).to_have_text("Estimate from 4,096 bytes")
        expect(first.locator("#entropy-alert-card")).to_have_attribute("data-state", "descriptive")
    finally:
        context.close()


def audio_signal_checks(browser, base):
    """A real stereo Web Audio graph, independent of physical input hardware."""
    from playwright.sync_api import expect
    page = browser.new_page(accept_downloads=True)
    page.add_init_script("""(() => {
      window.audioFixtureRequests=[];window.audioFixtureTracks=[];window.audioFixtureContexts=[];
      navigator.mediaDevices.enumerateDevices=async()=>[{kind:'audioinput',deviceId:'stereo-fixture',label:'Line In fixture'}];
      navigator.mediaDevices.getUserMedia=async options=>{
        audioFixtureRequests.push(options);
        const context=new AudioContext();audioFixtureContexts.push(context);await context.resume();
        const tone=context.createOscillator(),gain=context.createGain(),opposite=context.createGain();
        const stereo=context.createChannelMerger(2),output=context.createMediaStreamDestination();
        gain.gain.value=.5;opposite.gain.value=-1;tone.connect(gain);
        gain.connect(stereo,0,0);gain.connect(opposite);opposite.connect(stereo,0,1);
        stereo.connect(output);tone.start();audioFixtureTracks.push(...output.stream.getTracks());return output.stream;
      };
    })();""")
    try:
        page.goto(base + "/api-sources.html")
        page.locator("#lab-kind").select_option("linein")
        page.wait_for_function("()=>(document.querySelectorAll('#lab-audio-device option').length===2)")
        page.locator("#lab-once").click()
        expect(page.locator("#lab-status")).to_contain_text("Choose a line-in")
        assert page.evaluate("audioFixtureRequests.length") == 0
        page.locator("#lab-audio-device").select_option("stereo-fixture")
        page.locator("#lab-refresh").fill("50")
        page.locator("#lab-bytes").fill("65536")
        for channel in ("left", "mix", "right"):
            page.locator("#lab-audio-channel").select_option(channel)
            page.locator("#lab-once").click()
            expect(page.locator("#lab-download")).to_be_enabled(timeout=10000)
            with page.expect_download() as downloaded:
                page.locator("#lab-download").click()
            data=Path(downloaded.value.path()).read_bytes()
            assert len(data)==65536
            if channel=="mix":
                assert not any(data), "opposite stereo channels should cancel only in explicit mix mode"
                expect(page.locator("#lab-transport-info")).to_contain_text("Silent input")
            else:
                assert any(data), "Sample once emitted initial zeros or downmixed opposite stereo channels"
                expect(page.locator("#lab-transport-info")).to_contain_text("dBFS")
            assert page.evaluate("audioFixtureTracks.every(track=>track.readyState==='ended')")
            assert page.evaluate("audioFixtureRequests.at(-1).audio.deviceId.exact") == "stereo-fixture"
            page.evaluate("Promise.all(audioFixtureContexts.filter(context=>context.state!=='closed').map(context=>context.close()))")
    finally:
        page.close()


def comparison_checks(browser, base):
    from playwright.sync_api import expect
    page = browser.new_page(accept_downloads=True)
    try:
        page.goto(base + "/api-sources.html")
        page.locator("#lab-kind").select_option("counter")
        page.locator("#lab-bytes").fill("4096")
        page.locator("#lab-once").click()
        page.locator("#lab-pin").click()
        expect(page.locator("#lab-reference")).to_have_value("pinned")
        # Create a file in the page so the test doesn't send a large buffer
        # through Playwright. Seek just beyond the former 32 MiB file limit.
        page.locator("#lab-kind").select_option("file")
        page.evaluate("""() => {
            const input = document.querySelector('#lab-file'), data = new DataTransfer();
            data.items.add(new File([new Uint8Array(33554432), new Uint8Array(4096).fill(233),
                new Uint8Array([23,80,93,0])], 'pages.bin'));
            input.files = data.files;
            input.dispatchEvent(new Event('change', {bubbles:true}));
        }""")
        page.locator("#lab-file-page").fill("8193")
        page.locator("#lab-file-go").click()
        expect(page.locator("#lab-download")).to_be_enabled()
        expect(page.locator("#lab-overlay-note")).to_be_visible()
        expect(page.locator("#entropy")).to_have_text("0.000000")
        for bit in range(8):
            page.locator("#lab-plane").select_option(str(bit))
            wait_paint(page)
            assert page.evaluate("""bit => {
                const pixels = id => document.getElementById(id).getContext('2d').getImageData(0,0,64,64).data;
                const pin = pixels('lab-reference-map'), sample = pixels('lab-byte-map');
                for (let i = 0; i < 4096; i++) {
                    if (pin[i*4] !== ((i >> bit) & 1)*255 || sample[i*4] !== ((233 >> bit) & 1)*255) return false;
                }
                return true;
            }""", bit)
        with page.expect_download() as full:
            page.locator("#lab-download").click()
        assert Path(full.value.path()).read_bytes() == bytes([233])*4096
        assert full.value.suggested_filename.endswith("-33554432-33558528.bin")
        page.locator("#lab-file-next").click()
        expect(page.locator("#lab-file-next")).to_be_disabled()
        with page.expect_download() as tail:
            page.locator("#lab-download").click()
        assert Path(tail.value.path()).read_bytes() == bytes([23,80,93,0])
        page.locator("#lab-file-prev").click()
        expect(page.locator("#lab-file-page")).to_have_value("8193")
        expect(page.locator("#lab-download")).to_be_enabled()
        page.locator("#analysis-offset").fill("8")
        page.locator("#lab-file-page").fill("8194")
        page.locator("#lab-file-page").press("Enter")
        expect(page.locator("#lab-status")).to_contain_text("Start byte must be within")
        expect(page.locator("#lab-download")).to_be_disabled()
        page.locator("#lab-reference").select_option("off")
        expect(page.locator("#lab-reference-view")).to_be_hidden()
        assert page.locator("#lab-pinned").evaluate("option => option.disabled")
    finally:
        page.close()


def browser_checks(base, peer, artifacts, chromium, udp_port, http_url, engine="chromium"):
    from playwright.sync_api import expect, sync_playwright
    with sync_playwright() as playwright:
        if engine=="firefox":
            browser=playwright.firefox.launch(headless=True,firefox_user_prefs={"media.navigator.streams.fake":True,"media.navigator.permission.disabled":True,"media.autoplay.default":0,"gfx.webrender.software":True,"layers.acceleration.disabled":True})
        else:
            browser=playwright.chromium.launch(executable_path=chromium or None,headless=True,args=["--no-sandbox","--disable-dev-shm-usage","--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream"])
        shannon_precision_checks(browser, base)
        audio_signal_checks(browser, base)
        comparison_checks(browser, base)
        context=browser.new_context(viewport={"width":1440,"height":1000},device_scale_factor=2,accept_downloads=True)
        context.add_init_script("""(() => {
          window.labTracks=[];window.labAudioTracks=[];window.labMediaRequests=[];window.mediaDelay=0;window.serialClosed=0;
          const media=navigator.mediaDevices;
          if(media){const original=media.getUserMedia.bind(media);media.getUserMedia=async options=>{
            labMediaRequests.push(options);
            const delay=mediaDelay,stream=await original(options);labTracks.push(...stream.getTracks());
            const audioTracks=stream.getAudioTracks.bind(stream);
            stream.getAudioTracks=()=>{
              const tracks=audioTracks();labAudioTracks.push(...tracks);
              for(const track of tracks){
                const add=track.addEventListener.bind(track);
                // Firefox ignores synthetic media events unless this
                // test-only listener opts in. Hardware events are trusted.
                // Other engines ignore the optional fourth argument.
                track.addEventListener=(type,listener,options)=>add(type,listener,options,type==='ended');
              }
              return tracks;
            };
            if(delay)await new Promise(resolve=>setTimeout(resolve,delay));return stream;
          };}
          Object.defineProperty(navigator,'serial',{configurable:true,value:{requestPort:async()=>({
            open:async()=>{},close:async()=>{serialClosed++;},
            readable:new ReadableStream({pull(c){c.enqueue(Uint8Array.of(1,2,3,4));},cancel(){}})
          })}});
        })();""")
        page=context.new_page();errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
        page.goto(base+"/api-sources.html")
        page.locator('a[href="/api-randomness.html"]').click()
        page.locator('[data-source="counter"]').click()
        expect(page.locator(".metrics b").first).to_have_text("8.0000")
        page.locator("#bit").select_option("0")
        expect(page.locator("#high")).to_have_text("1")
        page.locator("#fft").click()
        expect(page.locator("#plotTitle")).to_have_text("dB · cycles/byte")
        for sample, correlation in ((b"abcd", "1.0000"), (b"abab", "-1.0000"),
                                    (bytes([5,6,0,1]), "0.2097"), (b"aaaa", "—"),
                                    (b"aaab", "—"), (b"ab", "—")):
            page.locator("#file").set_input_files({"name":"pairs.bin","mimeType":"application/octet-stream",
                                                   "buffer":sample})
            expect(page.locator(".metrics b").nth(1)).to_have_text(correlation)
        page.locator("#size").select_option("1024")
        page.locator("#file").set_input_files({"name":"slices.bin","mimeType":"application/octet-stream",
                                               "buffer":bytes(1024)+b"tail"})
        page.locator("#next").click()
        expect(page.locator("#nbytes")).to_have_text("4 bytes")
        with page.expect_download() as compact_download:
            page.locator("#save").click()
        assert Path(compact_download.value.path()).read_bytes()==b"tail"
        assert page.evaluate("labMediaRequests.length") == 0
        for index, (mode, label, side, facing) in enumerate((
            ("gray", "Grayscale", 32, "auto"), ("rgb", "RGB8", 19, "user"), ("rgba", "RGBA8", 16, "environment")
        )):
            page.locator('[data-source="media"]').click()
            page.locator("#single").check()
            choice=page.locator("#cameraFacing")
            if index==0:
                expect(choice).to_have_value("auto")
            if choice.is_enabled():
                choice.select_option(facing)
            else:
                expect(page.locator("#facingHint")).to_contain_text("automatic camera selection only")
            preference=choice.input_value()
            page.locator("#cameraFormat").select_option(mode)
            expect(page.locator("#cameraHint")).to_contain_text(label)
            assert page.evaluate("labMediaRequests.length") == index
            page.locator("#camera").click()
            expect(page.locator("#media")).to_be_hidden(timeout=12000)
            constraints=page.evaluate("labMediaRequests.at(-1).video")
            if preference=="auto":
                assert "facingMode" not in constraints
            else:
                assert constraints["facingMode"]=={"ideal":preference}
            expect(page.locator("#facingReport")).to_be_visible()
            expect(page.locator("#videoFormat")).to_contain_text(label)
            with page.expect_download() as camera:
                page.locator("#save").click()
            assert camera.value.suggested_filename == f"entropy-camera-{label.lower()}-{side}x{side}-1024.bin"
            assert len(Path(camera.value.path()).read_bytes()) == 1024
            assert page.evaluate("labTracks.every(track=>track.readyState==='ended')")
        page.locator('nav a[href="/api-sources.html"]').click()
        page.locator("#lab-kind").select_option("counter")
        page.locator("#lab-bytes").fill("4096")
        page.locator("#lab-once").click()
        expect(page.locator("#lab-download")).to_be_enabled()
        expect(page.locator("#entropy")).to_have_text("8.000000")
        wait_meters(page,**{"lab-input-frames":1,"lab-analysis-frames":1})
        with page.expect_download() as downloaded:
            page.locator("#lab-download").click()
        assert Path(downloaded.value.path()).read_bytes()==bytes(range(256))*16
        page.locator("#lab-record").click()
        page.locator("#lab-kind").select_option("constant")
        page.locator("#lab-once").click()
        expect(page.locator("#lab-download")).to_be_enabled()
        expect(page.locator("#entropy")).to_have_text("0.000000")
        page.locator("#lab-record").click()
        assert page.locator("#lab-measurements tbody tr").count()==2
        expect(page.locator("#lab-measurements tbody tr").nth(0).locator("td").nth(3)).to_have_text("8.000000")
        expect(page.locator("#lab-measurements tbody tr").nth(1).locator("td").nth(3)).to_have_text("0.000000")
        with page.expect_download() as exported:
            page.locator("#lab-export").click()
        records=json.loads(Path(exported.value.path()).read_text())
        assert [record["statistics"]["entropy"] for record in records["records"]]==[8,0]
        expect(page.locator("#lab-input-unit")).to_have_text("sample")
        expect(page.locator("#lab-analysis-unit")).to_have_text("window")
        page.locator("#lab-kind").select_option("counter")
        page.locator("#lab-transform").select_option("lsb")
        page.locator("#lab-once").click();expect(page.locator("#lab-download")).to_be_enabled()
        expect(page.locator("#entropy")).to_have_text("1.000000")
        page.locator("#lab-transform").select_option("xor");page.locator("#lab-refresh").fill("20")
        page.locator("#lab-once").click();expect(page.locator("#lab-download")).to_be_enabled()
        expect(page.locator("#entropy")).to_have_text("0.000000")
        wait_meters(page,**{"lab-input-frames":2,"lab-analysis-frames":1})
        page.locator("#lab-transform").select_option("raw")
        page.locator("#lab-start").click()
        page.wait_for_function("()=>(Number(document.getElementById('lab-input-frames').textContent.replaceAll(',',''))>5)")
        page.locator("#pause-plots").click();wait_paint(page);page.wait_for_timeout(200)
        frames=number(page,"lab-input-frames");analyzed=number(page,"lab-analysis-frames");frozen=page.locator("#sample-info").inner_text()
        page.wait_for_timeout(250)
        assert number(page,"lab-input-frames")>frames and number(page,"lab-analysis-frames")==analyzed
        assert page.locator("#sample-info").inner_text()==frozen
        page.locator("#lab-record").click()
        with page.expect_download() as paused_export:page.locator("#lab-export").click()
        paused_record=json.loads(Path(paused_export.value.path()).read_text())["records"][-1]
        assert paused_record["frozen"] and paused_record["sampleAgeMs"]>=200
        assert paused_record["capturedAt"]<paused_record["recordedAt"]==paused_record["timestamp"]
        assert paused_record["meter"]["scope"]=="source-session" and paused_record["meter"]["measuredAt"]==paused_record["recordedAt"]
        assert paused_record["meter"]["frames"]>paused_record["window"]["frame"]
        page.locator("#pause-plots").click()
        page.wait_for_function("()=>(Number(document.getElementById('lab-analysis-frames').textContent.replaceAll(',',''))>"+str(analyzed)+")")
        page.locator("#lab-stop").click();expect(page.locator("#lab-start")).to_be_enabled()
        desktop=assert_layout(page,2)
        page.screenshot(path=str(artifacts/"sources-desktop.png"),full_page=True)
        for width in [320,390,768]:
            page.set_viewport_size({"width":width,"height":844});wait_paint(page);assert_layout(page,1)
        page.set_viewport_size({"width":390,"height":844});wait_paint(page)
        page.screenshot(path=str(artifacts/"sources-mobile.png"),full_page=True)
        caption=page.locator("#lab-measurements caption").bounding_box()
        table=page.locator("#lab-measurements").bounding_box()
        assert caption["width"]>=table["width"]-2 and caption["height"]<50,(caption,table)
        page.locator("#lab-measurements").screenshot(path=str(artifacts/"measurements-mobile.png"))
        page.set_viewport_size({"width":1440,"height":1000})
        page.locator("#lab-kind").select_option("pattern")
        page.locator("#lab-pattern").fill("zz")
        page.locator("#lab-once").click();expect(page.locator("#lab-status")).to_have_attribute("data-state","error")
        page.locator("#lab-kind").select_option("crypto")
        page.locator("#lab-once").click();expect(page.locator("#lab-download")).to_be_enabled()
        page.locator("#lab-kind").select_option("pattern");page.locator("#lab-pattern").fill("00ff")
        # One large sample verifies the expanded browser cap. Analysis stays
        # on its existing bounded window; normal sample defaults stay small.
        page.locator("#lab-kind").select_option("crypto")
        page.locator("#lab-transform").select_option("raw")
        page.locator("#lab-bytes").fill("8388608")
        page.locator("#lab-once").click()
        expect(page.locator("#lab-download")).to_be_enabled()
        wait_meters(page,**{"lab-input-bytes":8388608})
        page.locator("#lab-bytes").fill("4096")
        for kind in ["crypto","pattern","camera","microphone","media","serial"]:
            print(f"{engine}: capture {kind}",flush=True)
            page.locator("#lab-kind").select_option(kind)
            if kind in ("camera", "media"):
                chooser = page.locator("#lab-camera-facing")
                expect(chooser).to_be_visible()
                before = page.evaluate("labMediaRequests.length")
                if chooser.is_enabled():
                    chooser.select_option("user" if kind == "camera" else "environment")
                preference = chooser.input_value()
                assert page.evaluate("labMediaRequests.length") == before
            else:
                expect(page.locator("#lab-camera-facing")).to_be_hidden()
            page.locator("#lab-once").click()
            try:
                expect(page.locator("#lab-download")).to_be_enabled(timeout=15000)
            except AssertionError:
                print("Capture state:",page.locator("#lab-status").inner_text(),page.evaluate("({requests:labMediaRequests,tracks:labTracks.map(t=>({kind:t.kind,state:t.readyState}))})"),flush=True)
                page.screenshot(path=str(artifacts/f"{kind}-failure.png"))
                raise
            if kind in ["camera","microphone","media"]:
                page.wait_for_function("()=>labTracks.every(track=>track.readyState==='ended')")
                expect(page.locator("#lab-video")).to_be_hidden()
            if kind in ("camera", "media"):
                capture = page.evaluate("labMediaRequests.at(-1)")
                expected = None if preference == "auto" else {"ideal": preference}
                assert capture["video"].get("facingMode") == expected
                assert page.evaluate("labMediaRequests.length") == before + 1
                expect(page.locator("#lab-camera-info")).to_be_visible()
            if kind=="serial":
                page.wait_for_function("()=>(serialClosed>0)")
                expect(page.locator("#lab-input-bytes")).to_have_text("4")
        # A shared grant serves both inputs. Switching analysis must not open
        # either device again, or confuse PCM metadata and camera bytes.
        page.locator("#lab-kind").select_option("media")
        if page.locator("#lab-camera-facing").is_enabled():
            page.locator("#lab-camera-facing").select_option("user")
        captures=page.evaluate("labMediaRequests.length")
        page.locator("#lab-start").click()
        expect(page.locator("#lab-source-info")).to_contain_text("PCM16LE mono",timeout=15000)
        page.wait_for_function("""()=>['audio','camera'].every(id =>
            document.getElementById(id+'-history').getAttribute('d')?.includes(' L'))""")
        assert page.evaluate("labMediaRequests.at(-1).audio && !!labMediaRequests.at(-1).video")
        if page.locator("#lab-camera-facing").input_value() == "user":
            assert page.evaluate("labMediaRequests.at(-1).video.facingMode.ideal") == "user"
        page.locator("#lab-monitor").select_option("camera")
        expect(page.locator("#lab-source-info")).to_contain_text("RGB8")
        expect(page.locator("#lab-download")).to_be_enabled()
        assert page.evaluate("labMediaRequests.length")==captures+1
        page.locator("#lab-stop").click()
        page.wait_for_function("()=>labTracks.every(track=>track.readyState==='ended')")
        expect(page.locator("#lab-video")).to_be_hidden()
        # Discovery never captures; a removed exact input cannot fall back to
        # the microphone. Device names and actual PCM capture use fake media.
        captures=page.evaluate("labMediaRequests.length")
        page.locator("#lab-kind").select_option("microphone")
        page.wait_for_function("()=>(document.querySelectorAll('#lab-audio-device option').length>1)")
        assert page.evaluate("labMediaRequests.length")==captures
        device=page.locator("#lab-audio-device option").nth(1).get_attribute("value")
        page.locator("#lab-audio-device").select_option(device)
        page.locator("#lab-once").click()
        expect(page.locator("#lab-download")).to_be_enabled()
        assert page.evaluate("labMediaRequests.at(-1).audio.deviceId.exact")==device
        assert page.evaluate("labTracks.every(track=>track.readyState==='ended')")
        expect(page.locator("#lab-source-info")).to_contain_text("PCM16LE mono")
        page.evaluate("""device=>{
            window.restoreAudioInputs=navigator.mediaDevices.enumerateDevices.bind(navigator.mediaDevices);
            navigator.mediaDevices.enumerateDevices=async()=> (await restoreAudioInputs()).filter(input=>input.deviceId!==device);
        }""",device)
        page.locator("#lab-audio-refresh").click()
        expect(page.locator("#lab-audio-device option:checked")).to_have_text("Selected input unavailable")
        captures=page.evaluate("labMediaRequests.length")
        page.locator("#lab-start").click()
        expect(page.locator("#lab-status")).to_contain_text("unavailable")
        assert page.evaluate("labMediaRequests.length")==captures
        page.evaluate("navigator.mediaDevices.enumerateDevices=restoreAudioInputs")
        page.locator("#lab-audio-refresh").click()
        expect(page.locator("#lab-audio-device option:checked")).not_to_have_text("Selected input unavailable")
        page.locator("#lab-start").click()
        expect(page.locator("#lab-status")).to_contain_text("Source active")
        # End the same audio-track object delivered to the adapter. The generic
        # track log also contains previous captures and camera tracks.
        page.evaluate("""() => {
            const track=labAudioTracks.findLast(track=>track.readyState==='live');
            if(!track)throw new Error('Expected a live selected audio input');
            track.stop();
            track.dispatchEvent(new Event('ended'));
        }""")
        expect(page.locator("#lab-status")).to_contain_text("disconnected")
        assert page.evaluate("labTracks.every(track=>track.readyState==='ended')")
        page.set_viewport_size({"width":390,"height":844})
        assert not page.evaluate("document.documentElement.scrollWidth>innerWidth")
        page.locator("#lab-audio-device").scroll_into_view_if_needed()
        page.screenshot(path=str(artifacts/"audio-input-mobile.png"))
        page.set_viewport_size({"width":1440,"height":1000})
        page.locator("#lab-audio-device").select_option("")
        page.evaluate("mediaDelay=250")
        captures=page.evaluate("labMediaRequests.length")
        page.locator("#lab-start").click()
        page.wait_for_function("count=>labMediaRequests.length>count",arg=captures)
        page.locator("#lab-stop").click();page.wait_for_timeout(500)
        assert page.evaluate("labTracks.every(track=>track.readyState==='ended')")
        page.evaluate("mediaDelay=0")
        # Stop while camera permission is unresolved; late tracks must close.
        page.locator("#lab-kind").select_option("camera")
        page.locator("#lab-show-preview").check()
        page.evaluate("mediaDelay=250")
        page.locator("#lab-start").click();page.locator("#lab-stop").click()
        page.evaluate("mediaDelay=0")
        page.locator("#lab-start").click()
        expect(page.locator("#lab-video")).to_be_visible()
        page.wait_for_timeout(600)
        expect(page.locator("#lab-video")).to_be_visible()
        page.locator("#lab-stop").click()
        assert page.evaluate("labTracks.every(track=>track.readyState==='ended')")
        expect(page.locator("#lab-video")).to_be_hidden()
        page.locator("#lab-kind").select_option("file")
        page.locator("#lab-file").set_input_files({"name":"counter.bin","mimeType":"application/octet-stream","buffer":bytes(range(256))*40})
        page.locator("#lab-start").click()
        expect(page.locator("#lab-start")).to_be_enabled()
        expect(page.locator("#lab-download")).to_be_enabled()
        wait_meters(page,**{"lab-input-bytes":10240,"lab-input-frames":3})
        expect(page.locator("#sample-info")).to_contain_text("sample #3")
        page.locator("#lab-refresh").fill("200")
        page.locator("#lab-start").click();expect(page.locator("#lab-download")).to_be_enabled()
        page.locator("#pause-plots").click();wait_paint(page)
        frozen=page.locator("#sample-info").inner_text()
        expect(page.locator("#lab-start")).to_be_enabled()
        assert page.locator("#sample-info").inner_text()==frozen
        expect(page.locator("#lab-status")).to_contain_text("plots frozen")
        # Socket page: the same instance, another instance and configured readers.
        page.goto(base+"/api-socket.html")
        page.locator("#lab-bytes").fill("4096")
        for kind in ["self-ws","self-http"]:
            page.locator("#lab-kind").select_option(kind);page.locator("#lab-once").click()
            expect(page.locator("#lab-download")).to_be_enabled()
            wait_meters(page,**{"lab-input-bytes":4096})
        # A browser-origin peer connection follows the upstream policy; use the
        # server bridge to connect peers without weakening that Origin policy.
        page.locator("#lab-kind").select_option("peer-ws");page.locator("#lab-url").fill(peer)
        page.locator("#lab-once").click();expect(page.locator("#lab-status")).to_have_attribute("data-state","error")
        page.locator("#lab-kind").select_option("bridge")
        page.wait_for_function("()=>(document.getElementById('lab-registered').options.length>=5)")
        for source in ["peer-ws","peer-http","self-ws","raw-ws","device","tcp","unix"]:
            page.locator("#lab-registered").select_option(source);page.locator("#lab-once").click()
            expect(page.locator("#lab-download")).to_be_enabled(timeout=15000)
            wait_meters(page,**{"lab-input-bytes":4096})
            expect(page.locator("#sample-info")).to_contain_text(source)
        page.locator("#lab-registered").select_option("udp")
        page.locator("#lab-start").click()
        expect(page.locator("#lab-transport-info")).to_contain_text("UDP listener bound")
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sender:
            sender.sendto(bytes(range(256))*4,("127.0.0.1",udp_port))
        expect(page.locator("#lab-download")).to_be_enabled();page.locator("#lab-stop").click()
        expect(page.locator("#entropy")).to_have_text("8.000000")
        page.locator("#lab-record").click()
        assert page.locator("#lab-measurements tbody tr").count()==4
        assert_layout(page,2);page.screenshot(path=str(artifacts/"socket-desktop.png"),full_page=True)
        page.set_viewport_size({"width":390,"height":844});wait_paint(page);assert_layout(page,1)
        page.screenshot(path=str(artifacts/"socket-mobile.png"),full_page=True)
        page.set_viewport_size({"width":1440,"height":1000})
        # A short, live TCP producer must advance without filling 64 KiB or closing.
        page.locator("#lab-registered").select_option("tcp-short");page.locator("#lab-bytes").fill("65536")
        page.locator("#lab-once").click();expect(page.locator("#lab-download")).to_be_enabled(timeout=2000)
        assert 0<number(page,"lab-input-bytes")<65536 and number(page,"lab-input-frames")==1
        expect(page.locator("#lab-transport-info")).to_contain_text("TCP producer connected")
        # Metadata stays separate from binary sampling; oversized WS frames give actionable feedback.
        page.locator("#lab-registered").select_option("raw-ws");page.locator("#lab-bytes").fill("128")
        page.locator("#lab-once").click();expect(page.locator("#lab-status")).to_have_attribute("data-state","error")
        expect(page.locator("#lab-status")).to_contain_text("Sample bytes")
        page.locator("#lab-kind").select_option("http");page.locator("#lab-http-route").select_option("registered")
        page.locator("#lab-bytes").fill("1024")
        for source in ["created","redirect"]:
            page.locator("#lab-registered").select_option(source);page.locator("#lab-once").click();expect(page.locator("#lab-download")).to_be_enabled()
            expect(page.locator("#lab-transport-info")).to_contain_text("201 Created" if source=="created" else "1 redirect")
            if source=="created":expect(page.locator("#lab-transport-info")).to_contain_text("not a redirect")
        registration_checks(page,artifacts)
        # No startup registry: direct CORS-enabled pages/redirects work; CORS denial is explained.
        page.goto(peer+"/api-socket.html")
        expect(page.locator("#lab-catalog-info")).to_contain_text("No registered sources are active")
        expect(page.locator("#lab-platform-info")).to_be_visible()
        catalog=page.request.get(peer+"/lab/sources").json()
        for kind in catalog["source_kinds"]:
            expect(page.locator("#lab-platform-info")).to_contain_text(kind)
        page.locator("#lab-kind").select_option("http");page.locator("#lab-bytes").fill("1024")
        assert page.locator("#lab-page-preset option").count()==8
        page.locator("#lab-url").fill(http_url+"/redirect");page.locator("#lab-once").click();expect(page.locator("#lab-download")).to_be_enabled()
        expect(page.locator("#lab-transport-info")).to_contain_text("redirect followed")
        page.locator("#lab-url").fill(http_url+"/created");page.locator("#lab-once").click();expect(page.locator("#lab-download")).to_be_enabled()
        expect(page.locator("#lab-transport-info")).to_contain_text("201 Created")
        page.locator("#lab-url").fill(http_url+"/no-cors");page.locator("#lab-once").click();expect(page.locator("#lab-status")).to_have_attribute("data-state","error")
        expect(page.locator("#lab-route-help")).to_contain_text("CORS")
        page.locator("#lab-http-route").select_option("registered")
        expect(page.locator("#lab-route-help")).to_contain_text("No HTTP sources are active")
        page.locator("#lab-once").click();expect(page.locator("#lab-status")).to_contain_text("-lab-sources=lab-sources.json")
        assert not errors,errors
        browser.close()
        return {"browser_errors":errors,"desktop":desktop,"comparison_records":len(records["records"]),
            "checks":"generators, exact binary/JSON downloads, XOR/LSB, metering/pause, media/serial release, late permission cancellation, file EOF, self/peer HTTP+WS, registered TCP/UDP/Unix/device, short TCP reads, UDP readiness, WebSocket schema feedback, 201/redirects, CORS without a registry, Origin policy, desktop/mobile"}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-binary",type=Path,default=Path("bin/entropy-server"))
    parser.add_argument("--artifacts",type=Path,required=True)
    parser.add_argument("--chromium",default="/usr/bin/chromium")
    parser.add_argument("--browser",choices=["chromium","firefox"],default="chromium")
    args=parser.parse_args();args.artifacts.mkdir(parents=True,exist_ok=True)
    binary=args.server_binary.resolve();a,b,udp=free_port(),free_port(),free_port(socket.SOCK_DGRAM)
    with tempfile.TemporaryDirectory(prefix="entropy-lab-",dir="/tmp") as temp,contextlib.ExitStack() as stack:
        web=http.server.ThreadingHTTPServer(("127.0.0.1",0),HTTPFixture)
        stack.callback(web.server_close);stack.callback(web.shutdown);threading.Thread(target=web.serve_forever,daemon=True).start()
        http_url=f"http://127.0.0.1:{web.server_port}"
        short_port=free_port()
        fixture_log=stack.enter_context((args.artifacts/"socket-fixture.log").open("w"))
        producer=subprocess.Popen(["python3",str(Path(__file__).with_name("lab_socket_fixture.py")),"tcp","--port",str(short_port),"--interval","0.1"],stdout=fixture_log,stderr=fixture_log)
        def stop_producer():
            if producer.poll() is None:producer.terminate()
            producer.wait(timeout=5)
        stack.callback(stop_producer)
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1",short_port),timeout=.1):break
            except OSError:time.sleep(.02)
        else:raise RuntimeError("TCP demo producer failed to listen")
        tcp=FixtureTCP(("127.0.0.1",0),BytesHandler);stack.callback(tcp.server_close);stack.callback(tcp.shutdown)
        threading.Thread(target=tcp.serve_forever,daemon=True).start()
        unix_path=str(Path(temp)/"source.sock")
        unix=socketserver.ThreadingUnixStreamServer(unix_path,BytesHandler);unix.daemon_threads=True
        stack.callback(unix.server_close);stack.callback(unix.shutdown)
        threading.Thread(target=unix.serve_forever,daemon=True).start()
        config={"sources":[
            {"id":"peer-ws","kind":"entropy-ws","endpoint":f"http://127.0.0.1:{b}"},
            {"id":"peer-http","kind":"entropy-http","endpoint":f"http://127.0.0.1:{b}"},
            {"id":"self-ws","kind":"entropy-ws","endpoint":f"http://127.0.0.1:{a}"},
            {"id":"raw-ws","kind":"websocket","endpoint":f"ws://127.0.0.1:{b}/stream?bytes=4096&refresh=20"},
            {"id":"tcp-short","kind":"tcp","endpoint":f"127.0.0.1:{short_port}"},
            {"id":"created","kind":"webpage","endpoint":http_url+"/created"},
            {"id":"redirect","kind":"webpage","endpoint":http_url+"/redirect"},
            {"id":"device","kind":"device","endpoint":"/dev/urandom"},
            {"id":"tcp","kind":"tcp","endpoint":f"127.0.0.1:{tcp.server_address[1]}"},
            {"id":"udp","kind":"udp","endpoint":f"127.0.0.1:{udp}"},
            {"id":"unix","kind":"unix","endpoint":unix_path}
        ]}
        config_path=Path(temp)/"sources.json";config_path.write_text(json.dumps(config))
        processes=[]
        try:
            for port,extra,name in [(b,(),"peer"),(a,("-lab-sources="+str(config_path),),"server")]:
                log=stack.enter_context((args.artifacts/(name+".log")).open("w"))
                processes.append(serve_process(binary,port,log,extra))
            results=browser_checks(f"http://127.0.0.1:{a}",f"http://127.0.0.1:{b}",args.artifacts,args.chromium,udp,http_url,args.browser)
        finally:
            for process in processes:process.send_signal(signal.SIGTERM)
            for process in processes:process.wait(timeout=10)
        assert all(process.returncode==0 for process in processes)
    results["shutdown"]={}
    for name in ["peer","server"]:
        log=(args.artifacts/(name+".log")).read_text()
        assert "drain=complete" in log
        results["shutdown"][name]=[line for line in log.splitlines() if "shutdown summary" in line or "shutdown connections" in line]
    (args.artifacts/"source-results.json").write_text(json.dumps(results,indent=2)+"\n")
    print(json.dumps(results,indent=2))


if __name__=="__main__":
    main()
