# Screenshots and project background

The [main README](../README.md) shows six of these pictures. This page has the
full gallery of the terminal client, the desktop windows and the browser pages,
followed by the project's origin with a Quantis PCI card and the earlier
interfaces. The Mac apps have no screenshot here yet.

## Server gallery and terminal client

The server's [browser gallery](browser-ui.md#endpoint-gallery) shows four
live responses on one page. In a wide terminal the client's
[adaptive full layout](client-terminal.md) places sample statistics,
history graphs and the waterfall side by side.

| Server — HTTP endpoint gallery | Client — wide terminal dashboard |
| --- | --- |
| [![Live HTTP gallery showing an RGB mosaic, bit-count heatmap, QR code and eight words with their SHA-256 digest](images/http-endpoint-gallery.webp)](images/http-endpoint-gallery.webp) | [![Wide terminal dashboard with sample statistics, history graphs and a byte-hue waterfall showing a repeating test pattern](images/client-fullscreen.png)](images/client-fullscreen.png) |

The optional [client waterfall](configuration.md#terminal-waterfall-and-colors)
in an 80-column, 32-row terminal:

![Entropy client with byte-hue waterfall](images/client-waterfall.png)

## Desktop GUIs

The GTK interface supports Linux, Windows and macOS. These current Linux captures
show a GUI-launched server with live readiness, LAB and profiling controls, and
a client receiving HTTP samples with acquisition performance and a live waterfall.
The demonstration uses loopback networking and an operating-system seed source.

| Server — live health and startup controls | Client — live waterfall and acquisition performance |
| --- | --- |
| [![Entropy server GUI with live READY health, LAB controls and profiling startup option](images/desktop-gui-server-controls.webp)](images/desktop-gui-server-controls.webp) | [![Entropy client GUI with HTTP acquisition performance, Shannon assessment and byte-hue waterfall](images/desktop-gui-client-performance.webp)](images/desktop-gui-client-performance.webp) |

Select an image for the full-size view. The [desktop guide](desktop-gui.md)
includes Linux and Windows launch instructions, the [macOS launcher](macos.md), the Options editor and more
platform screenshots.

## Browser interface

In the [compact Randomness lab](https://fantuz.github.io/entropy-service/),
compare a repeating counter with Web Crypto. The counter has a flat histogram,
but the trace reveals the repetition. [Source Lab](source-labs.md)
keeps separate histories for a camera and microphone.

| Counter and Web Crypto | Camera and microphone (synthetic Chromium inputs) |
| --- | --- |
| [![A flat counter histogram and repeating byte trace](images/randomness-lab-counter.webp)](images/randomness-lab-counter.webp) | [![Source Lab with separate Shannon histories for synthetic video and audio](images/source-lab-media.webp)](images/source-lab-media.webp) |

The same compact interface is available in light and dark. Use **Dark mode**
in the toolbar; the choice is remembered across pages. Plot labels follow the
theme while sample colors and statistics keep their meaning.

| Standard / light | Dark |
| --- | --- |
| ![Light interface](images/interface-light.png) | ![Dark interface](images/interface-dark.png) |

The browser LAB pages add interactive source comparisons and stream diagnostics:

| Source LAB — spectrum and sample history | Socket LAB — byte trace and histogram |
| --- | --- |
| [![Source LAB displaying the spectrum and RGB history of browser Web Crypto samples](images/source-lab-live.webp)](images/source-lab-live.webp) | [![Socket LAB displaying the byte trace and histogram of a live server WebSocket stream](images/socket-lab-live.webp)](images/socket-lab-live.webp) |

These captures use browser Web Crypto and server DRBG samples respectively.
Browser-only tools remain available without server LAB routes. Registered
server sources are opt-in with `-enable-lab=true` and, under the default split,
must use the private listener (normally
`http://127.0.0.1:6061/api-socket.html`). See the
[source and socket LAB guide](source-labs.md) for source selection,
sampling controls and interpretation.

<details>
<summary>Earlier November 2026 interface</summary>

These screenshots show the earlier Matrix-inspired appearance; routes and
analysis controls remain available in the shared light/dark interface.

[![Homepage — curated API and demonstration navigation](images/homepage-preview.webp)](images/homepage.webp)

[![Stream analysis — histogram, bit balance, waveform and FFT](images/stream-analysis-preview.webp)](images/stream-analysis.webp)

</details>


The project began around a legacy Quantis PCI QRNG. Historical Linux output
supplied by the maintainer records `179a:0001`, `quantis_pci` driver **2.9**,
core version **`0x040a1201`** and **`/dev/qrandom0`**. EasyQuantis 20.2.3 also
recognized the card and reported approximately 4 Mbit/s with one module.
These are historical observations, rather than current-kernel qualification.

Massimiliano Fantuzzi's [18.x kernel patch notes](https://gist.github.com/fantuz/8deb4eeb6963645bfb9ccd2bbe9116a7)
and [20.x kernel patch notes](https://gist.github.com/fantuz/d45080e87e438ded307979b3402f9950)
record the Linux 5.x adaptation work. They need review before reuse on current
kernels, particularly MMIO caching, procfs handlers and readiness/deadline
support; see the [driver guide](hardware-drivers.md). Hardware-driver
maintenance is separate from this Go suite, which can also use the OS CSPRNG.

<details>
<summary>Historical interface gallery (February–March 2026)</summary>

These historical screenshots illustrate removed page URLs and earlier layouts; follow the linked current `api-*.html` browser pages instead.

**Terminal client** — diagnostics in the terminal.

<img width="640" height="360" alt="Terminal entropy-client diagnostics" src="https://github.com/user-attachments/assets/72b2adf4-376c-405e-9460-13a34190ed9a" />

**Historical stream-analysis view** — pictured URL `/stream.html` (removed); current browser page: [`/api-stream.html`](../cmd/entropy-server/web/api-stream.html) using WebSocket `/stream`.

<img width="640" height="360" alt="Historical stream-analysis interface" src="https://github.com/user-attachments/assets/de76d3b0-4916-4cdf-adb0-7ae5e08ce6ae" />

**Historical byte preview** — pictured URL `/bytes.html` (removed); current browser page: [`/api-bytes.html`](../cmd/entropy-server/web/api-bytes.html), using WebSocket `/bytes`.

<img width="640" height="360" alt="Byte preview interface" src="https://github.com/user-attachments/assets/8d2d4846-5d3b-42e7-bad9-1081aa830177" />

**Historical words page** — pictured URL `/words.html` (now a compatibility redirect); current browser page: [`/api-words.html`](../cmd/entropy-server/web/api-words.html), using WebSocket `/words`.

<img width="640" height="360" alt="Word generation interface" src="https://github.com/user-attachments/assets/b65895bc-2da6-4a3b-9d31-ec3431c08988" />

**Historical colour page** — pictured URL `/colors.html` (removed); current browser page: [`/api-colors.html`](../cmd/entropy-server/web/api-colors.html), using WebSocket `/colors`.

<img width="640" height="360" alt="Colour display interface" src="https://github.com/user-attachments/assets/c305b5dc-314b-4cdf-b0c0-2cab6bb49e53" />

**Historical file-analysis page** — pictured URL `/upload.html` (removed); current browser page: [`/api-upload.html`](../cmd/entropy-server/web/api-upload.html), using `POST /files`.

<img width="600" height="600" alt="File analysis interface" src="https://github.com/user-attachments/assets/3166ab74-4e09-400a-9325-92e10cbfc28e" />

**Metrics** — use `http://127.0.0.1:6061/metrics` for the default private
serving-root view.

<img width="647" height="755" alt="Historical metrics output" src="https://github.com/user-attachments/assets/cc4a0ba0-fec2-4d09-a6f9-1d08b581cc71" />

</details>
