"""Runs the existing Flask editor on a private loopback port."""
from __future__ import annotations

import hmac
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from urllib.parse import quote

from flask import abort, jsonify, request
from werkzeug.serving import make_server

import app as editor

COOKIE = "vtc_token"

# Qt WebEngine usually cannot decode H.264/AAC, so build a WebM copy for the
# preview only when playback fails. Exports still use the original data.
PREVIEW_SCRIPT = """<script>
(function () {
  const busy = new Set();
  function fix(node) {
    const video = node.tagName === 'SOURCE' ? node.parentElement : node;
    if (!video || video.tagName !== 'VIDEO') return;
    const src = node.getAttribute('src') || video.currentSrc;
    const match = src && src.match(/\\/uploads\\/([^?#]+)/);
    if (!match || match[1].startsWith('preview_') || busy.has(video)) return;
    busy.add(video);
    fetch('/desktop/preview?file=' + match[1]).then(r => r.json()).then(data => {
      if (!data.url) return;
      node.setAttribute('src', data.url);
      video.load();
    }).finally(() => busy.delete(video));
  }
  document.addEventListener('error', e => fix(e.target), true);
  window.addEventListener('load', () =>
    document.querySelectorAll('video').forEach(v => { if (v.error) fix(v.querySelector('source') || v); }));
})();
</script>"""


class EditorServer:
    def __init__(self) -> None:
        self._token = secrets.token_urlsafe(32)
        self._folder = Path(tempfile.mkdtemp(prefix="vtc_editor_"))
        self._previews: set[subprocess.Popen] = set()
        self._preview_lock = threading.Lock()
        editor.UPLOAD_FOLDER = str(self._folder)
        editor.app.debug = False
        editor.app.before_request(self._authorize)
        editor.app.after_request(self._decorate)
        editor.app.add_url_rule("/desktop/open", "desktop_open", self._open)
        editor.app.add_url_rule("/desktop/preview", "desktop_preview", self._preview)
        self._server = make_server("127.0.0.1", 0, editor.app, threaded=True)
        self.base_url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def url(self, path: str = "/") -> str:
        joiner = "&" if "?" in path else "?"
        return f"{self.base_url}{path}{joiner}_token={self._token}"

    def import_file(self, source: Path) -> str:
        """Hard-link (or copy) a local file into the editor; return its page URL.

        Only the desktop shell calls this, so no web request can name a path.
        """
        name = f"input_{uuid.uuid4().hex}{Path(source).suffix.lower()}"
        target = self._folder / name
        try:
            os.link(source, target)  # instant, no extra disk space
        except OSError:
            shutil.copyfile(source, target)  # different drive or filesystem
        return self.url(f"/desktop/open?file={quote(name)}")

    def _authorize(self):
        given = request.args.get("_token") or request.cookies.get(COOKIE) or ""
        if not hmac.compare_digest(given.encode(), self._token.encode()):
            abort(403)

    def _decorate(self, response):
        if request.args.get("_token"):
            response.set_cookie(COOKIE, self._token, httponly=True, samesite="Strict")
        if response.mimetype == "text/html" and not response.direct_passthrough:
            html = response.get_data(as_text=True)
            response.set_data(html.replace("</body>", PREVIEW_SCRIPT + "</body>"))
        return response

    def _uploaded(self) -> Path:
        path = self._folder / os.path.basename(request.args.get("file", ""))
        if not path.is_file():
            abort(404)
        return path

    def _open(self):
        source = self._uploaded()
        _, ffprobe, available = editor.find_ffmpeg_bins()
        if not available:
            return editor.render_index(video_filename=None, error="FFmpeg and FFprobe were not found.")
        return editor.render_loaded_video(str(source), ffprobe)

    def _preview(self):
        source = self._uploaded()
        ffmpeg, _, available = editor.find_ffmpeg_bins()
        if not available:
            abort(503)
        target = self._folder / f"preview_{source.stem}.webm"
        with self._preview_lock:
            if not target.exists():
                partial = target.with_suffix(".part.webm")
                process = subprocess.Popen(
                    [ffmpeg, "-y", "-v", "error", "-i", str(source),
                     "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=-2:'min(480,ih)'",
                     "-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "1M",
                     "-c:a", "libopus", "-ac", "2", str(partial)])
                self._previews.add(process)
                code = process.wait()
                self._previews.discard(process)
                if code != 0:
                    return jsonify(error="Preview conversion failed"), 500
                partial.replace(target)
        return jsonify(url=f"/uploads/{quote(target.name)}")

    def stop(self) -> None:
        states = [editor.current_process]
        states += [job["process"] for job in list(editor.merge_jobs.values())]
        states += [job["process"] for batch in list(editor.batches.values()) for job in batch["jobs"]]
        for state in states:
            with state["lock"]:
                state["cancel"] = True
                process = state.get("proc")
                if process and process.poll() is None:
                    process.terminate()
        for process in list(self._previews):
            process.kill()
        self._server.shutdown()
        self._server.server_close()
        shutil.rmtree(self._folder, ignore_errors=True)
