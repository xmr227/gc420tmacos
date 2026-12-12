#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Etikettendruck für Zebra GC420t – macOS-Edition.

Sendet ZPL direkt als RAW-Daten an die Druckwarteschlange (lp -o raw).
Dadurch wird das Papierformat des Druckertreibers (z. B. A4) vollständig
ignoriert – die Etikettengröße kommt aus diesem Programm.

Benötigt: macOS mit Standard-Python 3 (/usr/bin/python3). Keine externen
Python-Pakete; für Bildrasterung wird das in macOS enthaltene `sips`
verwendet (unten im Temp-Ordner).
"""
import os
import subprocess
import sys
import tempfile
import threading

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
except Exception:
    tk = None

DPMM = 8
MARGIN_DOTS = 16
MAX_LABEL_MM = 104.6

PRESETS = [
    ('75 x 50 mm',   75,  50),
    ('100 x 150 mm', 100, 150),
    ('Eigene Größe', None, None),
]


def get_number(text, default):
    try:
        v = float(str(text).strip().replace(',', '.'))
        return v if v > 0 else default
    except Exception:
        return default


def get_int(text, default):
    v = get_number(text, default)
    return max(1, int(v))


def zpl_text(s):
    if not s:
        return ''
    return s.replace('\\', '_').replace('^', '_').replace('~', '_')


def encode_hex(mono):
    return ''.join('%02X' % b for b in mono)


def rotate_gray(w, h, gray, deg):
    if deg == 90:
        out = bytearray(w * h)
        for y in range(h):
            base = y * w
            for x in range(w):
                out[x * h + (h - 1 - y)] = gray[base + x]
        return h, w, out
    if deg == 180:
        out = bytearray(w * h)
        for y in range(h):
            base = y * w
            for x in range(w):
                out[(h - 1 - y) * w + (w - 1 - x)] = gray[base + x]
        return w, h, out
    if deg == 270:
        out = bytearray(w * h)
        for y in range(h):
            base = y * w
            for x in range(w):
                out[(w - 1 - x) * h + y] = gray[base + x]
        return h, w, out
    return w, h, gray


def auto_contrast(w, h, gray):
    hist = [0] * 256
    for g in gray:
        hist[g] += 1
    clip = len(gray) // 100
    acc = 0
    lo = 0
    for i in range(256):
        acc += hist[i]
        if acc > clip:
            lo = i
            break
    acc = 0
    hi = 255
    for i in range(255, -1, -1):
        acc += hist[i]
        if acc > clip:
            hi = i
            break
    if hi - lo <= 10:
        return gray
    lut = bytearray(256)
    for i in range(256):
        v = int(round((i - lo) * 255.0 / (hi - lo)))
        lut[i] = 0 if v < 0 else (255 if v > 255 else v)
    return bytearray(lut[g] for g in gray)


def adjust_brightness(gray, b):
    if not b:
        return gray
    lut = bytearray(256)
    for i in range(256):
        v = i + b
        lut[i] = 0 if v < 0 else (255 if v > 255 else v)
    return bytearray(lut[g] for g in gray)


def threshold_or_dither(gray, w, h, dither, threshold):
    rowbytes = (w + 7) >> 3
    mono = bytearray(rowbytes * h)
    if not dither or w < 2 or h < 2:
        thr = max(0, min(255, int(threshold)))
        for y in range(h):
            base = y * w
            dbase = y * rowbytes
            for x in range(w):
                if gray[base + x] < thr:
                    mono[dbase + (x >> 3)] |= 0x80 >> (x & 7)
    else:
        buf = [float(g) for g in gray]
        for y in range(h):
            base = y * w
            dbase = y * rowbytes
            for x in range(w):
                idx0 = base + x
                old = buf[idx0]
                new = 0.0 if old < 128 else 255.0
                err = old - new
                if new == 0.0:
                    mono[dbase + (x >> 3)] |= 0x80 >> (x & 7)
                if x + 1 < w:
                    buf[idx0 + 1] += err * 7 / 16
                if y + 1 < h:
                    below = idx0 + w
                    if x > 0:
                        buf[below - 1] += err * 3 / 16
                    buf[below] += err * 5 / 16
                    if x + 1 < w:
                        buf[below + 1] += err / 16
    return mono, rowbytes


def load_bmp_gray(path):
    data = open(path, 'rb').read()
    if data[:2] != b'BM' or len(data) < 54:
        raise ValueError('Keine BMP-Daten')
    off = int.from_bytes(data[10:14], 'little')
    w = int.from_bytes(data[18:22], 'little', signed=True)
    h = int.from_bytes(data[22:26], 'little', signed=True)
    bpp = int.from_bytes(data[28:30], 'little')
    if w <= 0 or h == 0 or bpp not in (24, 32):
        raise ValueError('Nicht unterstütztes BMP (%dx%d, %d bpp)' % (w, h, bpp))
    flip = h > 0
    h = abs(h)
    px = bpp // 8
    stride = ((w * px + 3) // 4) * 4
    gray = bytearray(w * h)
    for row in range(h):
        src = off + ((h - 1 - row) * stride if flip else row * stride)
        if src < 0 or src + w * px > len(data):
            raise ValueError('BMP unvollständig')
        base = row * w
        for x in range(w):
            o = src + x * px
            g = (data[o] * 11 + data[o + 1] * 59 + data[o + 2] * 30) // 100
            if px == 4:
                a = data[o + 3]
                if a < 255:
                    g = (g * a + 255 * (255 - a)) // 255
            gray[base + x] = g
    return w, h, gray


def probe_size(path):
    out = subprocess.run(['sips', '-g', 'pixelWidth', '-g', 'pixelHeight', path],
                         capture_output=True, text=True)
    if out.returncode != 0:
        return None, None
    w = h = None
    for line in out.stdout.splitlines():
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        key = parts[0].rstrip(':')
        try:
            val = int(parts[-1])
        except Exception:
            continue
        if key == 'pixelWidth':
            w = val
        elif key == 'pixelHeight':
            h = val
    return w, h


def sips_convert(path, fmt, width_px, suffix):
    tmp = os.path.join(tempfile.gettempdir(),
                       'gc420t_%s_%d.%s' % (suffix, threading.get_ident(), fmt))
    r = subprocess.run(['sips', '-s', 'format', fmt,
                        '--resampleWidth', str(int(width_px)),
                        path, '--out', tmp],
                       capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp):
        raise ValueError('sips fehlgeschlagen: %s' % (r.stderr or '').strip())
    return tmp


def image_to_gray(path, dst_w, dst_h):
    w, h = probe_size(path)
    if not w or not h:
        raise ValueError('Bildgröße konnte nicht gelesen werden')
    scale = min(dst_w / float(w), dst_h / float(h))
    sw = max(1, int(round(w * scale)))
    tmp = sips_convert(path, 'bmp', sw, 'raster')
    try:
        return load_bmp_gray(tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


_THR_LUT_CACHE = {}


def _thr_lut(thr):
    lut = _THR_LUT_CACHE.get(thr)
    if lut is None:
        lut = bytes(1 if i < thr else 0 for i in range(256))
        _THR_LUT_CACHE[thr] = lut
    return lut


def gray_content_bbox(w, h, gray, thr=245):
    """Liefert (links, oben, rechts, unten) des bedruckten Bereichs oder None."""
    if w < 2 or h < 2:
        return None
    lut = _thr_lut(thr)
    top = -1
    bottom = -1
    for y in range(h):
        if min(gray[y * w:(y + 1) * w]) < thr:
            if top < 0:
                top = y
            bottom = y
    if top < 0:
        return None
    left = w
    right = -1
    for y in range(top, bottom + 1):
        base = y * w
        t = bytes(gray[base:base + w]).translate(lut)
        x = t.find(1)
        if x >= 0 and x < left:
            left = x
        x = t.rfind(1)
        if x > right:
            right = x
    if right < 0:
        return None
    return (left, top, right, bottom)


def content_crop_file(path, thr=245):
    """Erzeugt eine auf den bedruckten Bereich zugeschnittene Temp-Kopie.
    Gibt den Originalpfad zurueck, wenn kein Zuschnitt moeglich/noetig ist."""
    try:
        w, h = probe_size(path)
        if not w or not h or w < 4 or h < 4:
            return path
        cap = 1200
        scale = min(1.0, cap / float(max(w, h)))
        sw = max(1, int(round(w * scale)))
        tmp = sips_convert(path, 'bmp', sw, 'cropscan')
        try:
            gw, gh, gray = load_bmp_gray(tmp)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        bbox = gray_content_bbox(gw, gh, gray, thr)
        if not bbox:
            return path
        x0, y0, x1, y1 = bbox
        if x0 == 0 and y0 == 0 and x1 == gw - 1 and y1 == gh - 1:
            return path
        fx = w / float(gw)
        fy = h / float(gh)
        ox0 = max(0, int(x0 * fx) - 1)
        oy0 = max(0, int(y0 * fy) - 1)
        ox1 = min(w, int((x1 + 1) * fx) + 1)
        oy1 = min(h, int((y1 + 1) * fy) + 1)
        cw = ox1 - ox0
        ch = oy1 - oy0
        if cw < 2 or ch < 2 or (cw >= w and ch >= h):
            return path
        fd, out = tempfile.mkstemp(prefix='gc420t_crop_', suffix='.png')
        os.close(fd)
        r = subprocess.run(['sips', '-s', 'format', 'png',
                            '-c', str(ch), str(cw),
                            '--cropOffset', str(oy0), str(ox0),
                            path, '--out', out],
                           capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(out):
            try:
                os.remove(out)
            except OSError:
                pass
            return path
        return out
    except Exception:
        return path


def list_printers():
    printers = []
    out = subprocess.run(['lpstat', '-p'], capture_output=True, text=True)
    for line in out.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].lower().rstrip(':') in ('printer', 'drucker', 'ziel', 'destination'):
            if parts[1] not in printers:
                printers.append(parts[1])
    if not printers:
        out = subprocess.run(['lpstat', '-a'], capture_output=True, text=True)
        for line in out.stdout.splitlines():
            if not line.strip():
                continue
            name = line.split()[0]
            if name and not name.endswith(':') and name not in printers:
                printers.append(name)
    return printers


def send_zpl(printer, zpl):
    p = subprocess.run(['lp', '-d', printer, '-o', 'raw', '-t', 'Etikettendruck'],
                       input=zpl.encode('utf-8'), capture_output=True)
    if p.returncode != 0:
        msg = (p.stderr or p.stdout).decode('utf-8', 'replace').strip()
        raise RuntimeError(msg or 'lp konnte nicht drucken (Status %d)' % p.returncode)
    return True


def new_zpl(wmm, hmm, lines, font, barcode, barcode_h, qty, darkness, align,
            img_size=None, img_raster=None, img_dither=False, img_threshold=150,
            scale=100, img_off_x=0, img_off_y=0, img_auto=True, img_brightness=0,
            text_rot=0, with_border=False):
    pw = int(round(wmm * DPMM))
    ll = int(round(hmm * DPMM))
    margin = MARGIN_DOTS
    just = ('L', 'C', 'R')[max(0, min(2, int(align)))]
    k = max(0.5, min(4.0, scale / 100.0))
    sz = max(10, int(round(font * k)))
    bz = max(20, int(round(barcode_h * k)))

    sb = ['^XA', '^CI28']
    if darkness:
        sb.append('^MD%d' % int(darkness))
    sb.append('^PW%d' % pw)
    sb.append('^LL%d' % ll)
    sb.append('^LH0,0')
    if with_border:
        sb.append('^FO0,0^GB%d,%d,4^FS' % (pw, ll))

    clean = [zpl_text(l) for l in lines]
    has_text = any(l.strip() for l in clean)
    has_barcode = bool(barcode.strip())

    y = margin
    if img_size and img_raster:
        w0, h0 = img_size
        max_w = pw - 2 * margin
        dw = int(round(max_w * k))
        width_mm = getattr(img_raster, 'width_mm', 0)
        if width_mm > 0:
            dw = int(round(width_mm * DPMM * k))
        dw = max(1, dw)
        dh = max(1, int(round(dw * h0 / float(w0)))) if (w0 and h0) else ll - 2 * margin
        x0 = int((pw - dw) / 2) + img_off_x
        y0 = margin + img_off_y
        crop_left = min(-x0, dw - 1) if x0 < 0 else 0
        crop_top = min(-y0, dh - 1) if y0 < 0 else 0
        img_x = max(0, min(x0, pw - 1))
        img_y = max(0, min(y0, ll - 1))
        out_w, out_h, rowbytes, data = img_raster(dw, dh, img_dither, img_threshold,
                                                  crop_left, crop_top,
                                                  img_auto, img_brightness)
        strip_rows = 96
        rows_left = out_h
        yy = img_y
        pos = 0
        while rows_left > 0:
            rows = min(strip_rows, rows_left)
            ln = rows * rowbytes
            part = data[pos:pos + ln * 2]
            sb.append('^FO%d,%d^GFA,%d,%d,%d,%s^FS' % (img_x, yy, ln, ln, rowbytes, part))
            yy += rows
            pos += ln * 2
            rows_left -= rows
        y = img_y + out_h + 12

    if has_text:
        o = ('N', 'R', 'I', 'B')[max(0, min(3, int(round(text_rot / 90.0))))]
        if text_rot in (90, 270):
            avail_len = ll - y - margin
            if has_barcode:
                avail_len -= (bz + 24)
            if avail_len < 10:
                avail_len = 10
            max_lines = max(1, int((pw - 2 * margin) // sz))
            thickness = max(1, len(clean)) * sz
            x_strip = margin
            if just == 'C':
                x_strip = max(margin, int((pw - thickness) / 2))
            elif just == 'R':
                x_strip = max(margin, pw - margin - thickness)
            sb.append('^FO%d,%d^A0%s,%d,%d^FB%d,%d,0,%s,0^FD%s^FS'
                      % (x_strip, y, o, sz, sz, avail_len, max_lines, just,
                         '\\&'.join(clean)))
            y += avail_len + 12
        else:
            avail_h = ll - y - margin
            if has_barcode:
                avail_h -= (bz + 24)
            max_lines = max(1, int(avail_h // sz))
            sb.append('^FO%d,%d^A0%s,%d,%d^FB%d,%d,0,%s,0^FD%s^FS'
                      % (margin, y, o, sz, sz, pw - 2 * margin, max_lines, just,
                         '\\&'.join(clean)))
            y += max_lines * sz + 12

    if has_barcode:
        bct = zpl_text(barcode)
        module = max(1, int(round(2 * k)))
        est_dots = (11 * len(bct) + 46) * module
        if est_dots > (pw - 2 * margin):
            module = 1
            est_dots = (11 * len(bct) + 46) * module
        x = margin
        if just == 'C':
            x = max(margin, int((pw - est_dots) / 2))
        elif just == 'R':
            x = max(margin, pw - margin - est_dots)
        sb.append('^FO%d,%d^BY%d^BCN,%d,Y,N^FD%s^FS' % (x, y, module, bz, bct))

    sb.append('^PQ%d,0,0,N' % max(1, int(qty)))
    sb.append('^XZ')
    return '\n'.join(sb) + '\n'


if tk is not None:

    class App(object):
        def __init__(self, root):
            self.root = root
            root.title('Etikettendruck für Zebra (GC420t)')
            root.geometry('1240x860')
            root.minsize(1000, 700)

            self._photo = None
            self._photo_key = None
            self._crop_src = None
            self._crop_rot = None
            self._crop_key = None
            self._probe_cache = {}
            self._preview_job = None
            self.img_off_x = 0
            self.img_off_y = 0
            self._last_img_path = None
            self._img_item = None
            self._img_base = (0, 0)
            self._px_per_dot = 0
            self._drag = None

            main = ttk.Frame(root, padding=10)
            main.pack(fill='both', expand=True)
            left = ttk.Frame(main)
            left.pack(side='left', fill='both', expand=True, padx=(0, 12))
            right = ttk.Frame(main)
            right.pack(side='right', fill='both', expand=True)

            row = 0
            def add_label(text, r):
                ttk.Label(left, text=text, font=('Helvetica', 11, 'bold')).grid(
                    row=r, column=0, columnspan=6, sticky='we', pady=(10, 2))

            add_label('Drucker', row); row += 1
            self.var_printer = tk.StringVar()
            self.cmb_printer = ttk.Combobox(left, textvariable=self.var_printer, width=42, state='readonly')
            self.cmb_printer.grid(row=row, column=0, columnspan=3, sticky='we')
            ttk.Button(left, text='Aktualisieren', command=self.refresh_printers).grid(row=row, column=4, padx=6)
            row += 1

            add_label('Etikettengröße', row); row += 1
            self.var_size = tk.StringVar(value=PRESETS[1][0])
            self.cmb_size = ttk.Combobox(left, textvariable=self.var_size,
                                         values=[p[0] for p in PRESETS], state='readonly', width=42)
            self.cmb_size.grid(row=row, column=0, columnspan=3, sticky='we')
            self.cmb_size.bind('<<ComboboxSelected>>', self.on_preset)
            row += 1
            ttk.Label(left, text='Breite (mm):').grid(row=row, column=0, sticky='w')
            self.var_w = tk.StringVar(value='100')
            e_w = ttk.Entry(left, textvariable=self.var_w, width=8)
            e_w.grid(row=row, column=1, sticky='w', padx=4)
            ttk.Label(left, text='Höhe (mm):').grid(row=row, column=2, sticky='e')
            self.var_h = tk.StringVar(value='150')
            e_h = ttk.Entry(left, textvariable=self.var_h, width=8)
            e_h.grid(row=row, column=3, sticky='w', padx=4)
            ttk.Label(left, text='max. 104', foreground='#888888').grid(row=row, column=4, sticky='w')
            row += 1

            add_label('Deckkraft-Anpassung', row); row += 1
            self.var_dark = tk.IntVar(value=0)
            sc = tk.Scale(left, from_=-30, to=30, orient='horizontal', length=220,
                          variable=self.var_dark, showvalue=True)
            sc.grid(row=row, column=0, columnspan=3, sticky='w')
            ttk.Label(left, text='0 = Standard').grid(row=row, column=3, sticky='w')
            row += 1

            add_label('Skalierung des Inhalts (Text, Barcode, Bild)', row); row += 1
            self.var_scale = tk.IntVar(value=100)
            tk.Scale(left, from_=50, to=400, orient='horizontal', length=220,
                     resolution=5, variable=self.var_scale, showvalue=True).grid(
                row=row, column=0, columnspan=3, sticky='w')
            ttk.Label(left, text='100 % = original', foreground='#888888').grid(row=row, column=3, sticky='w')
            row += 1
            ttk.Label(left, text='Über 100 % ragt der Inhalt über den Etikettenrand hinaus (wird am Rand abgeschnitten).',
                      foreground='#888888').grid(row=row, column=0, columnspan=5, sticky='w')
            row += 1

            add_label('Textzeilen (eine Beschriftung pro Zeile)', row); row += 1
            self.txt_text = tk.Text(left, height=6, width=56, wrap='word')
            self.txt_text.grid(row=row, column=0, columnspan=5, sticky='we')
            self.txt_text.insert('1.0', 'Musterfirma GmbH\nMusterstraße 12\n12345 Musterstadt')
            self.txt_text.bind('<KeyRelease>', lambda e: self.schedule_preview())
            row += 1
            ttk.Label(left, text='Schriftgröße:').grid(row=row, column=0, sticky='w')
            self.var_font = tk.StringVar(value='48')
            ttk.Entry(left, textvariable=self.var_font, width=6).grid(row=row, column=1, sticky='w', padx=4)
            ttk.Label(left, text='Text-Drehung:').grid(row=row, column=2, sticky='w', padx=(16, 0))
            self.var_textrot = tk.StringVar(value='0°')
            ttk.Combobox(left, textvariable=self.var_textrot, width=6, state='readonly',
                         values=['0°', '90°', '180°', '270°']).grid(row=row, column=3, sticky='w', padx=4)
            row += 1

            add_label('Barcode (Code 128, leer = keiner)', row); row += 1
            self.var_barcode = tk.StringVar()
            ttk.Entry(left, textvariable=self.var_barcode, width=26).grid(row=row, column=0, columnspan=2, sticky='we', padx=(0, 8))
            ttk.Label(left, text='Höhe:').grid(row=row, column=2, sticky='e')
            self.var_bch = tk.StringVar(value='100')
            ttk.Entry(left, textvariable=self.var_bch, width=6).grid(row=row, column=3, sticky='w', padx=4)
            row += 1

            add_label('Bild drucken (PNG / JPG / PDF – Seite 1)', row); row += 1
            self.var_img = tk.StringVar()
            ttk.Entry(left, textvariable=self.var_img, width=40).grid(row=row, column=0, columnspan=4, sticky='we')
            ttk.Button(left, text='Datei…', command=self.pick_image).grid(row=row, column=4, padx=6)
            self.var_img.trace_add('write', lambda *a: self.schedule_preview())
            row += 1
            ttk.Label(left, text='Bildbreite (mm, 0 = voll):').grid(row=row, column=0, columnspan=2, sticky='w')
            self.var_imgw = tk.StringVar(value='0')
            ttk.Entry(left, textvariable=self.var_imgw, width=6).grid(row=row, column=2, sticky='w', padx=4)
            ttk.Label(left, text='Modus:').grid(row=row, column=3, sticky='w', padx=(10, 0))
            self.var_imgmode = tk.StringVar(value='Schwarz/Weiß (Logo)')
            cmb_mode = ttk.Combobox(left, textvariable=self.var_imgmode, width=20, state='readonly',
                                    values=['Schwarz/Weiß (Logo)', 'Dithering (Foto)'])
            cmb_mode.grid(row=row, column=4, columnspan=2, sticky='w', padx=4)
            row += 1
            ttk.Label(left, text='Schwelle:').grid(row=row, column=0, columnspan=2, sticky='w')
            self.var_threshold = tk.StringVar(value='150')
            ttk.Entry(left, textvariable=self.var_threshold, width=6).grid(row=row, column=2, sticky='w', padx=4)
            ttk.Label(left, text='Drehung:').grid(row=row, column=3, sticky='w', padx=(10, 0))
            self.var_imgrot = tk.StringVar(value='0°')
            cmb_rot = ttk.Combobox(left, textvariable=self.var_imgrot, width=6, state='readonly',
                                   values=['0°', '90°', '180°', '270°'])
            cmb_rot.grid(row=row, column=4, columnspan=2, sticky='w', padx=4)
            row += 1
            self.var_autocrop = tk.BooleanVar(value=True)
            ttk.Checkbutton(left, text='Automatisch auf Bedrucktes zuschneiden und ggf. drehen (Inhalt füllt das Etikett)',
                            variable=self.var_autocrop).grid(row=row, column=0, columnspan=5, sticky='w')
            self.var_autocrop.trace_add('write', lambda *a: self.schedule_preview())
            row += 1
            self.var_autocontrast = tk.BooleanVar(value=True)
            ttk.Checkbutton(left, text='Auto-Kontrast: dunkle Farbfelder aufhellen, damit Text lesbar bleibt',
                            variable=self.var_autocontrast).grid(row=row, column=0, columnspan=5, sticky='w')
            self.var_autocontrast.trace_add('write', lambda *a: self.schedule_preview())
            row += 1
            ttk.Label(left, text='Helligkeit:').grid(row=row, column=0, sticky='w')
            self.var_brightness = tk.IntVar(value=0)
            tk.Scale(left, from_=-100, to=100, orient='horizontal', length=220,
                     resolution=5, variable=self.var_brightness, showvalue=True).grid(
                row=row, column=1, columnspan=3, sticky='w')
            row += 1

            add_label('Ausrichtung', row); row += 1
            self.var_align = tk.StringVar(value='Mittig')
            ttk.Combobox(left, textvariable=self.var_align, width=12, state='readonly',
                         values=['Links', 'Mittig', 'Rechts']).grid(row=row, column=0, sticky='w')
            ttk.Label(left, text='Anzahl:').grid(row=row, column=1, sticky='e', padx=(20, 0))
            self.var_qty = tk.StringVar(value='1')
            ttk.Entry(left, textvariable=self.var_qty, width=6).grid(row=row, column=2, sticky='w', padx=4)
            ttk.Button(left, text='Testetikett', command=lambda: self.do_print(with_border=True)).grid(row=row, column=4, padx=6)
            row += 1

            self.var_numbering = tk.BooleanVar(value=False)
            self.var_numstart = tk.StringVar(value='1')
            ttk.Checkbutton(left, text='Aufsteigende Nummerierung', variable=self.var_numbering).grid(
                row=row, column=0, columnspan=2, sticky='w')
            ttk.Label(left, text='Start bei:').grid(row=row, column=2, sticky='e', padx=(16, 0))
            ttk.Entry(left, textvariable=self.var_numstart, width=6).grid(row=row, column=3, sticky='w', padx=4)
            row += 1
            ttk.Label(left, text='Die Nummer wird als letzte Textzeile mitgedruckt – eine fortlaufende Nummer pro Etikett.',
                      foreground='#666666', wraplength=380).grid(row=row, column=0, columnspan=5, sticky='w')
            row += 1
            self.var_numbering.trace_add('write', lambda *a: self.schedule_preview())
            self.var_numstart.trace_add('write', lambda *a: self.schedule_preview())

            btn_print = tk.Button(left, text='Drucken', font=('Helvetica', 15, 'bold'),
                                  bg='#0A66C2', fg='white', activebackground='#084e96',
                                  activeforeground='white', relief='flat', height=2,
                                  command=lambda: self.do_print())
            btn_print.grid(row=row, column=0, columnspan=5, sticky='we', pady=(16, 4))
            row += 1
            self.var_status = tk.StringVar(value='')
            ttk.Label(left, textvariable=self.var_status, foreground='#2E7D32').grid(
                row=row, column=0, columnspan=5, sticky='we')

            left.columnconfigure(0, weight=1)

            self.lbl_preview = ttk.Label(right, text='Vorschau – Bild anklicken und mit der Maus verschieben',
                                         font=('Helvetica', 11, 'bold'))
            self.lbl_preview.pack(anchor='w')
            self.canvas = tk.Canvas(right, bg='#FAFAFA', highlightthickness=0)
            self.canvas.pack(fill='both', expand=True)
            self.canvas.bind('<Configure>', lambda e: self.schedule_preview())
            self.canvas.bind('<Button-1>', self.on_canvas_down)
            self.canvas.bind('<B1-Motion>', self.on_canvas_drag)
            self.canvas.bind('<ButtonRelease-1>', self.on_canvas_up)

            for v in (self.var_w, self.var_h, self.var_font,
                      self.var_bch, self.var_imgw, self.var_threshold):
                v.trace_add('write', lambda *a: self.schedule_preview())
            for v in (self.var_barcode, self.var_align, self.var_imgmode, self.var_imgrot,
                      self.var_textrot):
                v.trace_add('write', lambda *a: self.schedule_preview())
            self.var_scale.trace_add('write', lambda *a: self.schedule_preview())
            self.var_brightness.trace_add('write', lambda *a: self.schedule_preview())

            self.refresh_printers()
            self.update_preview()

        def on_preset(self, *_):
            name = self.var_size.get()
            for p in PRESETS:
                if p[0] == name and p[1] is not None:
                    self.var_w.set(str(p[1]))
                    self.var_h.set(str(p[2]))
            self.schedule_preview()

        def pick_image(self):
            path = filedialog.askopenfilename(
                title='Bild oder PDF wählen',
                filetypes=[('Bilder und PDF', '*.png *.jpg *.jpeg *.pdf'),
                           ('PNG', '*.png'), ('JPEG', '*.jpg *.jpeg'),
                           ('PDF', '*.pdf'), ('Alle Dateien', '*')])
            if path:
                self.var_img.set(path)

        def refresh_printers(self):
            printers = list_printers()
            zebra = [p for p in printers if any(t in p.lower() for t in ('zebra', 'gc42', 'zdesigner'))]
            if zebra:
                printers = zebra
            self.cmb_printer['values'] = printers
            if printers:
                idx = 0
                for i, p in enumerate(printers):
                    if any(t in p.lower() for t in ('zebra', 'gc42', 'zdesigner')):
                        idx = i
                        break
                self.cmb_printer.current(idx)

        def get_text_lines(self):
            content = self.txt_text.get('1.0', 'end-1c')
            return content.split('\n') if content.strip() else []

        def cropped_source(self, path):
            if not path:
                return path
            try:
                mt = os.path.getmtime(path)
            except OSError:
                return path
            auto = bool(self.var_autocrop.get())
            wmm = get_number(self.var_w.get(), 100)
            hmm = get_number(self.var_h.get(), 150)
            key = (os.path.abspath(path), mt, auto, round(wmm, 1), round(hmm, 1))
            if self._crop_key == key and self._crop_src:
                return self._crop_src
            for old_f in (self._crop_src, self._crop_rot):
                if old_f and old_f != path and os.path.exists(old_f):
                    try:
                        os.remove(old_f)
                    except OSError:
                        pass
            self._crop_src = content_crop_file(path) if auto else path
            self._crop_rot = None
            if auto:
                src_p = self._crop_src
                try:
                    sw, sh = probe_size(src_p)
                except Exception:
                    sw, sh = None, None
                if sw and sh and sh > 0 and hmm > 0 and wmm > 0:
                    img_asp = sw / float(sh)
                    lab_asp = wmm / float(hmm)
                    # Drehen lohnt nur, wenn der Inhalt quer ist, das Etikett im
                    # Verhaeltnis schmaler ist und gedreht nichts abgeschnitten wird.
                    if img_asp > 1.02 and img_asp > lab_asp and (img_asp * lab_asp) <= 1.05:
                        fd, rot_p = tempfile.mkstemp(prefix='gc420t_rot_', suffix='.png')
                        os.close(fd)
                        r = subprocess.run(['sips', '-s', 'format', 'png', '-r', '90',
                                            src_p, '--out', rot_p],
                                           capture_output=True, text=True)
                        if r.returncode == 0 and os.path.exists(rot_p):
                            self._crop_rot = rot_p
                        else:
                            try:
                                os.remove(rot_p)
                            except OSError:
                                pass
            self._crop_key = key
            return self._crop_rot or self._crop_src

        def _probe(self, path):
            try:
                mt = os.path.getmtime(path)
            except OSError:
                return None, None
            key = (os.path.abspath(path), mt)
            if key in self._probe_cache:
                return self._probe_cache[key]
            w, h = probe_size(path)
            self._probe_cache[key] = (w, h)
            return w, h

        def preview_photo(self, path, wpx, rot_deg=0):
            if not path or wpx < 2:
                return None
            try:
                mt = os.path.getmtime(path)
            except OSError:
                return None
            key = (os.path.abspath(path), mt, int(wpx), int(rot_deg))
            if self._photo_key == key and self._photo:
                return self._photo
            try:
                tmp = sips_convert(path, 'png', wpx, 'preview')
            except ValueError:
                return None
            photo = None
            try:
                if rot_deg:
                    subprocess.run(['sips', '-r', str(int(rot_deg)), tmp],
                                   capture_output=True, text=True)
                photo = tk.PhotoImage(file=tmp)
            except Exception:
                photo = None
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            if photo:
                self._photo = photo
                self._photo_key = key
            return self._photo

        def schedule_preview(self, *_):
            if self._preview_job:
                self.root.after_cancel(self._preview_job)
            self._preview_job = self.root.after(250, self.update_preview)

        def on_canvas_down(self, e):
            self._drag = None
            if self._img_item is None:
                return
            x0, y0, x1, y1 = self.canvas.bbox(self._img_item)
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                self._drag = (e.x, e.y, self.img_off_x, self.img_off_y)
                self.canvas.configure(cursor='fleur')

        def on_canvas_drag(self, e):
            if not self._drag or self._img_item is None:
                return
            sx, sy = self._drag[0], self._drag[1]
            self.canvas.coords(self._img_item, self._img_base[0] + (e.x - sx),
                               self._img_base[1] + (e.y - sy))

        def on_canvas_up(self, e):
            if not self._drag:
                return
            self.canvas.configure(cursor='')
            sx, sy, bx, by = self._drag
            self._drag = None
            if self._px_per_dot > 0:
                self.img_off_x = bx + int(round((e.x - sx) / self._px_per_dot))
                self.img_off_y = by + int(round((e.y - sy) / self._px_per_dot))
            self.schedule_preview()

        def update_preview(self, *_):
            self._preview_job = None
            self._img_item = None
            cv = self.canvas
            cw = cv.winfo_width()
            ch = cv.winfo_height()
            if cw < 20 or ch < 20:
                return
            cv.delete('all')
            wmm = get_number(self.var_w.get(), 100)
            hmm = get_number(self.var_h.get(), 150)

            scale = min((cw - 24) / wmm, (ch - 24) / hmm)
            px_per_dot = scale / DPMM
            self._px_per_dot = px_per_dot
            rw = wmm * scale
            rh = hmm * scale
            ox = (cw - rw) / 2
            oy = (ch - rh) / 2
            cv.create_rectangle(ox, oy, ox + rw, oy + rh, fill='white', outline='black', width=2)

            k = max(0.5, min(4.0, self.var_scale.get() / 100.0))
            font_dots = max(10, int(get_number(self.var_font.get(), 48)))
            text_px = max(6, font_dots * k * px_per_dot)
            bch = max(20, int(round(get_number(self.var_bch.get(), 100) * k)))
            img_top_y = oy + 2

            img_path = self.var_img.get().strip()
            if img_path:
                img_path = self.cropped_source(img_path)
            lines = self.get_text_lines()
            barcode = self.var_barcode.get().strip()
            if self.var_numbering.get():
                lines = list(lines) + [str(int(get_number(self.var_numstart.get(), 1)))]

            if img_path:
                self.lbl_preview['text'] = 'Vorschau (%s x %s mm) – rot gestrichelt = Etikettenrand' % (wmm, hmm)
                if img_path != self._last_img_path:
                    self._last_img_path = img_path
                    self.img_off_x = 0
                    self.img_off_y = 0
                w0, h0 = self._probe(img_path)
                if w0 and h0:
                    rot = int(self.var_imgrot.get().replace('°', ''))
                    if rot in (90, 270):
                        w0, h0 = h0, w0
                    imgmm = get_number(self.var_imgw.get(), 0)
                    max_wmm = wmm - 32 / float(DPMM)
                    if imgmm <= 0 or imgmm > max_wmm:
                        imgmm = max_wmm
                    iw = max(2, imgmm * scale * k)
                    ih = iw * h0 / float(w0)
                    photo = self.preview_photo(img_path, iw, rot)
                    if photo:
                        ih = photo.height() * (iw / max(1, photo.width()))
                        ix = ox + (rw - iw) / 2 + self.img_off_x * px_per_dot
                        iy = oy + 2 * px_per_dot + self.img_off_y * px_per_dot
                        ix = max(ox - iw + 4, min(ix, ox + rw - 4))
                        iy = max(oy - ih + 4, min(iy, oy + rh - 4))
                        self._img_base = (ix, iy)
                        self._img_item = cv.create_image(ix, iy, anchor='nw', image=photo)
                        img_top_y = iy + ih + 4 * px_per_dot
                if self._img_item is not None:
                    cv.create_rectangle(ox, oy, ox + rw, oy + rh, outline='red', width=2, dash=(6, 4))
            else:
                self.lbl_preview['text'] = 'Vorschau (%s x %s mm)' % (wmm, hmm)

            text_h = 0
            if lines:
                justify = {'Links': 'left', 'Mittig': 'center', 'Rechts': 'right'}[self.var_align.get()]
                try:
                    rot_t = int(self.var_textrot.get().replace('°', ''))
                except Exception:
                    rot_t = 0
                common = dict(justify=justify, fill='black', text='\n'.join(lines),
                              font=('Helvetica', -int(round(text_px))))
                if rot_t in (90, 270):
                    strip_len = (oy + rh) - img_top_y - 6 * px_per_dot
                    if barcode:
                        strip_len -= bch * px_per_dot + 10 * px_per_dot
                    if strip_len < 10:
                        strip_len = 10
                    thick_px = max(1, len(lines)) * text_px
                    x_strip = 2 * px_per_dot
                    if self.var_align.get() == 'Mittig':
                        x_strip = max(2 * px_per_dot, (rw - thick_px) / 2)
                    elif self.var_align.get() == 'Rechts':
                        x_strip = max(2 * px_per_dot, rw - thick_px - 2 * px_per_dot)
                    h_est = thick_px
                    if rot_t == 90:
                        cv.create_text(ox + x_strip + h_est, img_top_y,
                                       anchor='nw', angle=270, width=strip_len, **common)
                    else:
                        cv.create_text(ox + x_strip, img_top_y + strip_len,
                                       anchor='nw', angle=90, width=strip_len, **common)
                    text_h = strip_len + 8 * px_per_dot
                elif rot_t == 180:
                    h_est = len(lines) * text_px * 1.35 + text_px
                    cv.create_text(ox + 2 + (rw - 4), img_top_y + h_est,
                                   anchor='nw', angle=180, width=max(10, rw - 4), **common)
                    text_h = (len(lines) - 1) * text_px * 1.35 + text_px
                else:
                    cv.create_text(ox + 2, img_top_y, anchor='nw', width=max(10, rw - 4), **common)
                    text_h = (len(lines) - 1) * text_px * 1.35 + text_px

            if barcode:
                bc_h = bch * px_per_dot
                bc_w = ((11 * len(barcode) + 23) * 2) * px_per_dot
                max_bc = (wmm * DPMM - 32) * px_per_dot
                align_idx = ['Links', 'Mittig', 'Rechts'].index(self.var_align.get())
                bx = ox + 16 * px_per_dot
                if align_idx == 1:
                    bx = ox + (rw - bc_w) / 2
                elif align_idx == 2:
                    bx = ox + rw - 16 * px_per_dot - bc_w
                y_top = img_top_y + text_h + 4 * px_per_dot
                y_bot = oy + rh - bc_h - 14 * px_per_dot
                y = y_top
                if not lines and not img_path:
                    y = max(oy + 4 * px_per_dot, y_bot)
                elif y_top + bc_h > oy + rh:
                    y = y_bot
                bar_x = max(ox, bx)
                for ch0 in barcode:
                    v = ord(ch0)
                    for k in range(4):
                        bw_mod = ((v + 3 * k) % 3) + 1
                        bw = max(1.0, bw_mod * 2 * k * px_per_dot)
                        cv.create_rectangle(bar_x, y, bar_x + bw, y + bc_h, fill='black', outline='')
                        bar_x += bw + 2 * px_per_dot
                        if bar_x > ox + rw:
                            break

        def do_print(self, with_border=False):
            self.var_status.set('')
            printer = self.var_printer.get().strip()
            if not printer:
                messagebox.showwarning('Etikettendruck', 'Bitte zuerst einen Drucker auswählen.')
                return
            if not any(t in printer.lower() for t in ('zebra', 'gc42')):
                if not messagebox.askyesno('Etikettendruck',
                        "Der Drucker '%s' sieht nicht nach einem Zebra-Drucker aus.\nNur Zebra-Drucker können ZPL ausgeben. Trotzdem fortfahren?" % printer):
                    return
            wmm = get_number(self.var_w.get(), 100)
            hmm = get_number(self.var_h.get(), 150)
            if wmm > MAX_LABEL_MM:
                messagebox.showwarning('Hinweis',
                    'Die Breite %s mm überschreitet die maximale Druckbreite des GC420t (104 mm).' % wmm)
            self.var_status.set('Drucken läuft…')
            threading.Thread(target=self._worker,
                             args=(printer, wmm, hmm, with_border),
                             daemon=True).start()

        def _worker(self, printer, wmm, hmm, with_border):
            try:
                sz = max(10, int(get_number(self.var_font.get(), 48)))
                bz = max(20, int(get_number(self.var_bch.get(), 100)))
                lines = self.get_text_lines()
                barcode = self.var_barcode.get().strip()
                numbering = bool(self.var_numbering.get())
                num_start = int(get_number(self.var_numstart.get(), 1))
                has_text = any(l.strip() for l in lines)
                has_bc = bool(barcode)

                img_path = self.var_img.get().strip()
                if img_path:
                    img_path = self.cropped_source(img_path)
                img_size = None
                img_raster = None
                if img_path:
                    w0, h0 = self._probe(img_path)
                    if not w0 or not h0:
                        raise ValueError('Bild/PDF konnte nicht gelesen werden: %s' % img_path)
                    rot = int(self.var_imgrot.get().replace('°', ''))
                    if rot in (90, 270):
                        w0, h0 = h0, w0
                    img_size = (w0, h0)
                    imgmm = get_number(self.var_imgw.get(), 0)
                    img_raster = lambda dw, dh, d, t, cl, ct, au, br: self._raster(
                        img_path, dw, dh, rot, d, t, cl, ct, au, br)
                    img_raster.width_mm = imgmm

                qty = get_int(self.var_qty.get(), 1)
                darkness = int(self.var_dark.get())
                align = ['Links', 'Mittig', 'Rechts'].index(self.var_align.get())
                dither = (self.var_imgmode.get() == 'Dithering (Foto)')
                threshold = int(get_number(self.var_threshold.get(), 150))

                scale_pct = int(self.var_scale.get())
                rot = int(self.var_imgrot.get().replace('°', ''))
                parts = []
                copies = qty if numbering else 1
                per_qty = 1 if numbering else qty
                for i in range(copies):
                    out_lines = list(lines) + [str(num_start + i)] if numbering else lines
                    parts.append(new_zpl(wmm, hmm, out_lines, sz, barcode, bz, per_qty, darkness, align,
                                  img_size=img_size, img_raster=img_raster,
                                  img_dither=dither, img_threshold=threshold,
                                  scale=scale_pct, img_off_x=self.img_off_x,
                                  img_off_y=self.img_off_y,
                                  img_auto=self.var_autocontrast.get(),
                                  img_brightness=int(self.var_brightness.get()),
                                  text_rot=int(self.var_textrot.get().replace('°', '')),
                                  with_border=with_border))
                send_zpl(printer, ''.join(parts))
                self._ui(lambda: self.var_status.set(
                    'Gesendet: %d Etikett(en) an %s (%s x %s mm).' % (qty, printer, wmm, hmm)))
            except Exception as e:
                self._ui(lambda: messagebox.showerror('Fehler', str(e)))

        @staticmethod
        def _raster(path, dw, dh, rot, dither, threshold, crop_left, crop_top,
                    auto_contrast_on=True, brightness=0):
            rw = dh if rot in (90, 270) else dw
            rh = dw if rot in (90, 270) else dh
            gw, gh, gray = image_to_gray(path, rw, rh)
            gw, gh, gray = rotate_gray(gw, gh, gray, rot)
            if crop_left > 0 or crop_top > 0:
                crop_left = min(crop_left, gw - 1)
                crop_top = min(crop_top, gh - 1)
                nw = gw - crop_left
                nh = gh - crop_top
                g2 = bytearray(nw * nh)
                for y in range(nh):
                    src = (y + crop_top) * gw + crop_left
                    g2[y * nw:(y + 1) * nw] = gray[src:src + nw]
                gray = g2
                gw, gh = nw, nh
            if auto_contrast_on:
                gray = auto_contrast(gw, gh, gray)
            gray = adjust_brightness(gray, int(brightness))
            mono, rowbytes = threshold_or_dither(gray, gw, gh, dither, threshold)
            return gw, gh, rowbytes, encode_hex(mono)

        def _ui(self, fn):
            self.root.after(0, fn)


def main():
    if tk is None:
        print('Tkinter ist nicht verfügbar. Bitte python3 von macOS installieren.')
        sys.exit(1)
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
