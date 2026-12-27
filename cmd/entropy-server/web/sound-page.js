"use strict";

// Sound page controller. Kept in a file so the page needs no inline script.
const form = document.getElementById('controls');
const player = document.getElementById('player');
const download = document.getElementById('download');
const status = document.getElementById('status');
const button = form.querySelector('button');
let objectURL;

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  button.disabled = true;
  status.dataset.state = 'connecting';
  status.textContent = 'Generating';
  try {
    const query = new URLSearchParams(new FormData(form));
    const response = await fetch('/sound?' + query, { cache: 'no-store' });
    if (!response.ok) throw new Error('HTTP ' + response.status + ': ' + await response.text());
    const blob = await response.blob();
    player.pause();
    if (objectURL) URL.revokeObjectURL(objectURL);
    objectURL = URL.createObjectURL(blob);
    player.src = objectURL;
    download.href = objectURL;
    download.download = 'entropy-' + query.get('style') + '.wav';
    download.hidden = false;
    status.dataset.state = 'ready';
    status.textContent = 'Ready — press play';
  } catch (error) {
    status.dataset.state = 'error';
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

window.addEventListener('pagehide', (event) => {
  if (!event.persisted && objectURL) URL.revokeObjectURL(objectURL);
});
