#!/usr/bin/python3
"""Test del drag and drop con auto-scroll: la barra naranja tiene que quedar junto al cursor.

Abre la aplicación de verdad (WebKitGTK) con una copia de ejemplo.txt, aplica zoom con Ctrl+- / Ctrl+
y arrastra una línea hasta el borde inferior para que la página baje sola. Con el scroll ya parado,
comprueba:
  - que la barra está, según el DOM, a menos de una fila del cursor;
  - que la barra se PINTA donde dice el DOM (se hace una captura de la ventana y se busca el color
    de la barra). Este es el fallo que había con el zoom de WebKit: el DOM decía una cosa y en
    pantalla la barra salía cientos de píxeles más arriba o más abajo.

Los eventos de ratón son eventos GDK que se le pasan directamente al WebView: no mueven el ratón
del usuario, pero sí recorren el mismo camino que los reales dentro de WebKit. Sale una ventana
durante unos segundos por cada zoom; mejor no mover el ratón por encima mientras tanto.
Va por X11 (Xwayland) porque en Wayland no se puede capturar la ventana.

Uso:  tests/test_drag_scroll.py        (sale con código 1 si algo falla)
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["GDK_BACKEND"] = "x11"
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
import notas  # noqa: E402  (se relanza con /usr/bin/python3 si hace falta)
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

DROP_RGB = (0xE0, 0xA2, 0x43)   # --drop
TOLERANCE_PAINT = 3             # px entre la barra del DOM y la pintada
ZOOMS = [0, -2, 2]              # pulsaciones de Ctrl+ (positivo) o Ctrl- (negativo)


class Run:
    def __init__(self, steps, tmp):
        self.steps = steps
        self.result = None
        notas.LAST_FILE = tmp / "ultima_nota"
        f = tmp / "notas.txt"
        f.write_text((REPO / "ejemplo.txt").read_text(encoding="utf-8"), encoding="utf-8")
        self.win = notas.NotesWindow([f], 0, {})
        self.wv = self.win.webview
        self.win.show_all()
        mgr = self.wv.get_user_content_manager()
        mgr.register_script_message_handler("test")
        self.msgs = []
        mgr.connect("script-message-received::test",
                    lambda _m, r: self.msgs.append(json.loads(r.get_js_value().to_string())))
        self.pointer = Gdk.Display.get_default().get_default_seat().get_pointer()
        self.t = 0
        GLib.timeout_add(1500, self.start)
        GLib.timeout_add(30000, self.timeout)

    # --- utilidades ---
    def js(self, code):
        self.wv.evaluate_javascript(code, -1, None, None, None, None, None)

    def ask(self, expr):
        self.js(f"window.webkit.messageHandlers.test.postMessage(JSON.stringify({expr}))")

    def at(self, ms, fn):
        self.t += ms
        GLib.timeout_add(self.t, lambda: (fn(), False)[-1])

    def mouse(self, kind, x, y):
        e = Gdk.Event.new(kind)
        e.window = self.wv.get_window()
        e.send_event = True
        e.time = Gtk.get_current_event_time()
        e.x, e.y = float(x), float(y)
        e.set_device(self.pointer)
        if kind == Gdk.EventType.MOTION_NOTIFY:
            e.state = Gdk.ModifierType.BUTTON1_MASK
        else:
            e.button = 1
        self.wv.event(e)

    def key(self, keyval):
        e = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        e.window = self.win.get_window()
        e.send_event = True
        e.keyval = keyval
        e.state = Gdk.ModifierType.CONTROL_MASK
        self.win.event(e)

    def painted_bar(self):
        """Fila de la ventana (px) donde se ve la barra: la primera con muchos px seguidos de su color."""
        gw = self.wv.get_window()
        w, h = gw.get_width(), gw.get_height()
        pb = Gdk.pixbuf_get_from_window(gw, 0, 0, w, h)
        px, rs, n = pb.get_pixels(), pb.get_rowstride(), pb.get_n_channels()
        for y in range(h):
            run = 0
            for x in range(w):
                o = y * rs + x * n
                if all(abs(px[o + i] - DROP_RGB[i]) < 14 for i in range(3)):
                    run += 1
                    if run >= 60:
                        return y
                else:
                    run = 0
        return None

    # --- la prueba ---
    def start(self):
        for _ in range(abs(self.steps)):
            self.key(Gdk.KEY_plus if self.steps > 0 else Gdk.KEY_minus)
        # Factor px de la ventana / px de la página (con el zoom de WebKit no es 1).
        GLib.timeout_add(300, lambda: (self.ask(
            "(() => { const h = [...document.querySelectorAll('#active .handle')][2].getBoundingClientRect();"
            " return {x: h.left + h.width / 2, y: h.top + h.height / 2, iw: innerWidth}; })()"), False)[-1])
        GLib.timeout_add(600, self.drag)
        return False

    def drag(self):
        h = self.msgs[-1]
        k = self.wv.get_allocated_width() / h["iw"]
        H = self.wv.get_allocated_height()
        hx, hy = h["x"] * k, h["y"] * k
        self.k = k
        P, M = Gdk.EventType.BUTTON_PRESS, Gdk.EventType.MOTION_NOTIFY
        self.at(0, lambda: self.mouse(P, hx, hy))
        for y in (hy + 10, hy + 40, H / 2):
            self.at(50, lambda y=y: self.mouse(M, hx, y))
        self.at(100, lambda: self.mouse(M, hx, H - 8))          # al borde: auto-scroll
        self.at(2500, lambda: self.mouse(M, hx, H - 150))       # fuera del borde: para
        self.at(150, lambda: self.mouse(M, hx, H * 0.55))
        self.cursor = H * 0.55
        self.at(500, lambda: (self.js("document.getElementById('dragghost').style.visibility = 'hidden'"),
                              self.ask("(() => { const b = document.getElementById('dropline').getBoundingClientRect();"
                                       " const rows = [...document.querySelectorAll('#active .row')].map(r => r.getBoundingClientRect().height);"
                                       " return {bar: b.top + b.height / 2, hidden: dropline.classList.contains('hidden'),"
                                       " rowH: Math.max(...rows), scroll: scrollY, dragY: drag && drag.y}; })()")))
        self.at(300, self.measure)

    def measure(self):
        m = self.msgs[-1]
        k = self.k
        painted = self.painted_bar()
        dom = m["bar"] * k
        errors = []
        if m["scroll"] < 500:
            errors.append(f"la página apenas ha hecho scroll ({m['scroll']})")
        if m["hidden"]:
            errors.append("la barra está oculta")
        if abs(dom - self.cursor) > m["rowH"] * k:
            errors.append(f"barra (DOM) en {dom:.0f}px y cursor en {self.cursor:.0f}px")
        if painted is None:
            errors.append("no se ve la barra en la captura")
        elif abs(painted - dom) > TOLERANCE_PAINT:
            errors.append(f"barra pintada en {painted}px pero el DOM dice {dom:.0f}px")
        self.result = (m, painted, dom, errors)
        self.js("endDrag()")
        self.win.destroy()   # su "destroy" ya hace Gtk.main_quit()
        return False

    def timeout(self):
        if self.result is None:
            self.result = (None, None, None, ["tiempo agotado"])
            Gtk.main_quit()
        return False


def main():
    failed = False
    with tempfile.TemporaryDirectory() as tmp:
        for steps in ZOOMS:
            run = Run(steps, Path(tmp))
            Gtk.main()
            m, painted, dom, errors = run.result
            name = "sin zoom" if not steps else f"Ctrl{'+' if steps > 0 else '-'} ×{abs(steps)}"
            detail = f"scroll={m['scroll']} cursor={run.cursor:.0f}px barraDOM={dom:.0f}px barraPintada={painted}px" if m else ""
            print(f"{'OK   ' if not errors else 'FALLO'} {name:12s} {detail}  {'; '.join(errors)}")
            failed |= bool(errors)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
