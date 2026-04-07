# import script for KiCAD schematic files into 
# Circuittikz either for use in a LaTeX document
# or as basis for Manim animations
#
# Uwe Zimmermann, Uppsala, 2022-08-05

import argparse
import math
import re
import numpy as np

keywords = [
    r"(wire)",
    r"($comp)",
    r"($endcomp)",
    r"(l device:)\s+(.+)\s+(.+)",
    r"(p)\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)",
    r"^\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)",
    r"^\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)\s+R([-+]?[0-9]+)",
]
keypatterns = {}
keypatterns['wire']    = re.compile(r"(wire)", re.IGNORECASE) 
keypatterns['wirepts'] = re.compile(r"\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)", re.IGNORECASE) 
keypatterns['comp']    = re.compile(r"(\$comp)", re.IGNORECASE) 
keypatterns['endcomp'] = re.compile(r"(\$endcomp)", re.IGNORECASE) 
keypatterns['L']       = re.compile(r"(l)\s+(.+):\s*(.+)\s+(.+)", re.IGNORECASE) 
keypatterns['P']       = re.compile(r"(p)\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)", re.IGNORECASE) 
keypatterns['F1']      = re.compile(r"(F\s1)\s+\"(.+)\"", re.IGNORECASE) 
keypatterns['pos']     = re.compile(r"^\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)\s+([-+]?[0-9]+)", re.IGNORECASE) 
keypatterns['dir']     = re.compile(r"^\s+([-+]?[01])\s+([-+]?[01])\s+([-+]?[01])\s+([-+]?[01])", re.IGNORECASE) 
keypatterns['dev_R']   = re.compile(r"^\s*R\s*$", re.IGNORECASE) 
keypatterns['dev_C']   = re.compile(r"^\s*C\s*$", re.IGNORECASE) 
keypatterns['dev_L']   = re.compile(r"^\s*L\s*$", re.IGNORECASE) 
keypatterns['dev_D']   = re.compile(r"^\s*D\s*$", re.IGNORECASE) 
keypatterns['dev_DZ']  = re.compile(r"^\s*D_ZENER\s*$", re.IGNORECASE) 
keypatterns['dev_DS']  = re.compile(r"^\s*D_SCHOTTKY\s*$", re.IGNORECASE) 
keypatterns['dev_LED'] = re.compile(r"^\s*LED\s*$", re.IGNORECASE) 
keypatterns['dev_VDC'] = re.compile(r"^\s*VDC\s*$", re.IGNORECASE) 
keypatterns['dev_VSIN']= re.compile(r"^\s*VSIN\s*$", re.IGNORECASE) 
keypatterns['dev_IDC'] = re.compile(r"^\s*IDC\s*$", re.IGNORECASE) 
keypatterns['dev_ISIN']= re.compile(r"^\s*ISIN\s*$", re.IGNORECASE) 
keypatterns['dev_NPN'] = re.compile(r"^\s*Q_NPN.*\s*$", re.IGNORECASE) 
keypatterns['dev_NMOS']= re.compile(r"^\s*Q_NMOS_DSG\s*$", re.IGNORECASE) 
keypatterns['dev_GND'] = re.compile(r"^\s*Earth\s*$", re.IGNORECASE) 

sf_default = 200  # scale factor between KiCAD units and cm

#--------------------------------------------------------------------------------

def _tex_escape_underscore(s: str) -> str:
    return s.replace("_", r"\_")


def _rot_matrix_degrees(deg: float) -> tuple[tuple[int, int], tuple[int, int]]:
    # KiCad rotations are typically multiples of 90 degrees.
    d = int(round(deg)) % 360
    if d == 0:
        return ((1, 0), (0, 1))
    if d == 90:
        return ((0, -1), (1, 0))
    if d == 180:
        return ((-1, 0), (0, -1))
    if d == 270:
        return ((0, 1), (-1, 0))
    # Fallback for odd rotations (rare in schematics): use float rotation.
    r = math.radians(deg)
    c = math.cos(r)
    s = math.sin(r)
    return ((c, -s), (s, c))


def _apply_lin2(m, v):
    (a, b), (c, d) = m
    x, y = v
    return (a * x + b * y, c * x + d * y)


def _kicad10_tokenize(text: str):
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch in ("(", ")"):
            yield ch
            i += 1
            continue
        if ch == '"':
            i += 1
            out = []
            while i < n:
                ch = text[i]
                if ch == "\\" and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
                if ch == '"':
                    i += 1
                    break
                out.append(ch)
                i += 1
            yield ("STR", "".join(out))
            continue
        # atom
        j = i
        while j < n and (not text[j].isspace()) and text[j] not in ("(", ")"):
            j += 1
        yield ("ATOM", text[i:j])
        i = j


def _kicad10_parse_sexpr(tokens_iter):
    tokens = list(tokens_iter)
    i = 0
    n = len(tokens)

    def parse_one():
        nonlocal i
        if i >= n:
            return None
        tok = tokens[i]
        i += 1
        if tok == "(":
            lst = []
            while True:
                if i >= n:
                    raise ValueError("Unterminated list")
                if tokens[i] == ")":
                    i += 1
                    break
                lst.append(parse_one())
            return lst
        if tok == ")":
            raise ValueError("Unexpected ')'")
        kind, val = tok
        if kind == "STR":
            return val
        try:
            if "." in val or "e" in val.lower():
                return float(val)
            return int(val)
        except ValueError:
            return val

    exprs = []
    while i < n:
        expr = parse_one()
        if expr is None:
            break
        exprs.append(expr)
    return exprs


def _kicad10_find_children(expr, head: str):
    if not isinstance(expr, list):
        return []
    return [x for x in expr if isinstance(x, list) and len(x) >= 1 and x[0] == head]


def _kicad10_get_first(expr, head: str):
    kids = _kicad10_find_children(expr, head)
    return kids[0] if kids else None


def _kicad10_get_prop(expr, key: str):
    for child in _kicad10_find_children(expr, "property"):
        # (property "Reference" "R16" ...)
        if len(child) >= 3 and child[1] == key:
            return child[2]
    return None


def _kicad10_is_true_flag(expr, head: str, flag: str):
    # (mirror y) or (mirror x)
    for child in _kicad10_find_children(expr, head):
        if len(child) >= 2 and child[1] == flag:
            return True
    return False


def _import_kicad10(text: str, sf: float):
    toks = iter(_kicad10_tokenize(text))
    sexprs = _kicad10_parse_sexpr(toks)
    if not sexprs or not isinstance(sexprs[0], list) or not sexprs[0] or sexprs[0][0] != "kicad_sch":
        raise ValueError("Not a KiCad 10+ .kicad_sch s-expression file")

    root = sexprs[0]
    latexoutput = []

    for wire in _kicad10_find_children(root, "wire"):
        pts = _kicad10_get_first(wire, "pts")
        if not pts:
            continue
        xys = _kicad10_find_children(pts, "xy")
        if len(xys) >= 2 and len(xys[0]) >= 3 and len(xys[1]) >= 3:
            x0, y0 = float(xys[0][1]), float(xys[0][2])
            x1, y1 = float(xys[1][1]), float(xys[1][2])
            latexoutput.append(r"\draw ({},{}) -- ({},{});".format(x0 / sf, -y0 / sf, x1 / sf, -y1 / sf))

    for sym in _kicad10_find_children(root, "symbol"):
        lib_id = None
        at = _kicad10_get_first(sym, "at")
        if at and len(at) >= 3:
            x0, y0 = float(at[1]), float(at[2])
            rot = float(at[3]) if len(at) >= 4 else 0.0
        else:
            continue

        for child in sym:
            if isinstance(child, list) and len(child) >= 2 and child[0] == "lib_id":
                lib_id = child[1]
                break
        if not lib_id:
            continue

        label = _tex_escape_underscore(_kicad10_get_prop(sym, "Reference") or "")
        value = _tex_escape_underscore(_kicad10_get_prop(sym, "Value") or "")

        m = _rot_matrix_degrees(rot)
        mirror_y = _kicad10_is_true_flag(sym, "mirror", "y")
        mirror_x = _kicad10_is_true_flag(sym, "mirror", "x")
        if mirror_x or mirror_y:
            # Apply mirror after rotation.
            mx = -1 if mirror_x else 1
            my = -1 if mirror_y else 1
            (a, b), (c, d) = m
            m = ((a * mx, b * my), (c * mx, d * my))

        def p_add(v):
            dx, dy = _apply_lin2(m, v)
            return (x0 + dx, y0 + dy)

        # Map common lib_ids to circuitikz elements.
        if lib_id.startswith("Device:R"):
            x1, y1 = p_add((0, +150))
            x2, y2 = p_add((0, -150))
            latexoutput.append(r"\draw ({},{}) to[R, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("Device:C"):
            x1, y1 = p_add((0, +150))
            x2, y2 = p_add((0, -150))
            latexoutput.append(r"\draw ({},{}) to[C, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("Device:L"):
            x1, y1 = p_add((0, +150))
            x2, y2 = p_add((0, -150))
            latexoutput.append(r"\draw ({},{}) to[american inductor, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("Device:LED"):
            x1, y1 = p_add((+150, 0))
            x2, y2 = p_add((-150, 0))
            latexoutput.append(r"\draw ({},{}) to[leDo, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("Device:D_Schottky"):
            x1, y1 = p_add((+150, 0))
            x2, y2 = p_add((-150, 0))
            latexoutput.append(r"\draw ({},{}) to[sDo, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("Device:D_Zener"):
            x1, y1 = p_add((+150, 0))
            x2, y2 = p_add((-150, 0))
            latexoutput.append(r"\draw ({},{}) to[zDo, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("Device:D"):
            x1, y1 = p_add((+150, 0))
            x2, y2 = p_add((-150, 0))
            latexoutput.append(r"\draw ({},{}) to[Do, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("pspice:VDC") or lib_id.startswith("pspice:VSIN"):
            x1, y1 = p_add((0, -200))
            x2, y2 = p_add((0, +200))
            el = "V" if "VDC" in lib_id else "sV"
            latexoutput.append(r"\draw ({},{}) to[{}, v=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, el, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("pspice:IDC") or lib_id.startswith("pspice:ISIN"):
            x1, y1 = p_add((0, +200))
            x2, y2 = p_add((0, -200))
            el = "I" if "IDC" in lib_id else "sI"
            latexoutput.append(r"\draw ({},{}) to[{}, i=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, el, label, value, x2 / sf, -y2 / sf))
        elif lib_id.startswith("power:GND"):
            # Use a rotated ground symbol; default circuitikz uses "ground" anchor.
            angle = int(round(rot)) % 360
            latexoutput.append(r"\draw ({},{}) node[ground, rotate={}]{{}};".format(x0 / sf, -y0 / sf, angle))
        else:
            latexoutput.append(r"\draw ({},{}) node[]{{{}}};".format(x0 / sf, -y0 / sf, _tex_escape_underscore(str(lib_id))))

    return latexoutput


def _import_kicad_legacy(lines, sf: float):
    latexoutput = []
    key = False
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        i += 1

        if keypatterns['wire'].search(line):
            if i >= n:
                break
            line2 = lines[i]
            i += 1
            result = keypatterns['wirepts'].search(line2)
            if result is not None:
                x0 = int(result.group(1))
                y0 = int(result.group(2))
                x1 = int(result.group(3))
                y1 = int(result.group(4))
                latexoutput.append(r"\draw ({},{}) -- ({},{});".format(x0 / sf, -y0 / sf, x1 / sf, -y1 / sf))

        if keypatterns['comp'].search(line):
            device = ""
            label = ""
            value = ""
            x0 = None
            a = 1
            b = 0
            c = 0
            d = 1
            while keypatterns['endcomp'].search(line) is None:
                if i >= n:
                    break
                line = lines[i]
                i += 1
                result = keypatterns['L'].search(line)
                if result is not None:
                    device = result.group(3)
                    label = _tex_escape_underscore(result.group(4))
                result = keypatterns['P'].search(line)
                if result is not None:
                    x0 = int(result.group(2))
                    y0 = int(result.group(3))
                result = keypatterns['F1'].search(line)
                if result is not None:
                    value = _tex_escape_underscore(result.group(2))
                result = keypatterns['dir'].search(line)
                if result is not None:
                    a = int(result.group(1))
                    b = int(result.group(2))
                    c = int(result.group(3))
                    d = int(result.group(4))
            if x0 is not None:
                def p_add(v):
                    dx, dy = (a * v[0] + b * v[1], c * v[0] + d * v[1])
                    return (x0 + dx, y0 + dy)

                if keypatterns['dev_R'].search(device) is not None:
                    x1, y1 = p_add((0, +150))
                    x2, y2 = p_add((0, -150))
                    latexoutput.append(r"\draw ({},{}) to[R, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_C'].search(device) is not None:
                    x1, y1 = p_add((0, +150))
                    x2, y2 = p_add((0, -150))
                    latexoutput.append(r"\draw ({},{}) to[C, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_L'].search(device) is not None:
                    x1, y1 = p_add((0, +150))
                    x2, y2 = p_add((0, -150))
                    latexoutput.append(r"\draw ({},{}) to[american inductor, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_D'].search(device) is not None:
                    x1, y1 = p_add((+150, 0))
                    x2, y2 = p_add((-150, 0))
                    latexoutput.append(r"\draw ({},{}) to[Do, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_DZ'].search(device) is not None:
                    x1, y1 = p_add((+150, 0))
                    x2, y2 = p_add((-150, 0))
                    latexoutput.append(r"\draw ({},{}) to[zDo, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_DS'].search(device) is not None:
                    x1, y1 = p_add((+150, 0))
                    x2, y2 = p_add((-150, 0))
                    latexoutput.append(r"\draw ({},{}) to[sDo, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_LED'].search(device) is not None:
                    x1, y1 = p_add((+150, 0))
                    x2, y2 = p_add((-150, 0))
                    latexoutput.append(r"\draw ({},{}) to[leDo, l=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_VDC'].search(device) is not None:
                    x1, y1 = p_add((0, -200))
                    x2, y2 = p_add((0, +200))
                    latexoutput.append(r"\draw ({},{}) to[V, v=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_VSIN'].search(device) is not None:
                    x1, y1 = p_add((0, -200))
                    x2, y2 = p_add((0, +200))
                    latexoutput.append(r"\draw ({},{}) to[sV, v=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_IDC'].search(device) is not None:
                    x1, y1 = p_add((0, +200))
                    x2, y2 = p_add((0, -200))
                    latexoutput.append(r"\draw ({},{}) to[I, i=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_ISIN'].search(device) is not None:
                    x1, y1 = p_add((0, +200))
                    x2, y2 = p_add((0, -200))
                    latexoutput.append(r"\draw ({},{}) to[sI, i=${}$, a=${}$] ({},{});".format(x1 / sf, -y1 / sf, label, value, x2 / sf, -y2 / sf))
                elif keypatterns['dev_GND'].search(device) is not None:
                    if (a == 1) and (b == 0):
                        angle = 0
                    elif (a == 0) and (b == 1):
                        angle = 270
                    elif (a == -1) and (b == 0):
                        angle = 180
                    elif (a == 0) and (b == -1):
                        angle = 90
                    else:
                        angle = 0
                    latexoutput.append(r"\draw ({},{}) node[ground, rotate={}]{{}};".format(x0 / sf, -y0 / sf, angle))
                elif keypatterns['dev_NPN'].search(device) is not None:
                    x1, y1 = p_add((100, 0))
                    if (a == 1) and (b == 0):
                        angle = 0
                    elif (a == 0) and (b == 1):
                        angle = 270
                    elif (a == -1) and (b == 0):
                        angle = 180
                    elif (a == 0) and (b == -1):
                        angle = 90
                    else:
                        angle = 0
                    latexoutput.append(r"\draw ({},{}) node[npn, rotate={}]{{{}}};".format(x1 / sf, -y1 / sf, angle, label))
                elif keypatterns['dev_NMOS'].search(device) is not None:
                    x1, y1 = p_add((100, 0))
                    if (a == 1) and (b == 0):
                        angle = 0
                    elif (a == 0) and (b == 1):
                        angle = 270
                    elif (a == -1) and (b == 0):
                        angle = 180
                    elif (a == 0) and (b == -1):
                        angle = 90
                    else:
                        angle = 0
                    latexoutput.append(r"\draw ({},{}) node[nigfete, rotate={}]{{{}}};".format(x1 / sf, -y1 / sf, angle, label))
                else:
                    latexoutput.append(r"\draw ({},{}) node[]{{{}}};".format(x0 / sf, -y0 / sf, _tex_escape_underscore(device)))

    return latexoutput

#========================================================================
# parse the file
#========================================================================

def main():
    parser = argparse.ArgumentParser(description="Import KiCad schematic into circuitikz/manim-friendly LaTeX.")
    parser.add_argument("path", nargs="?", help="Path to KiCad schematic (.sch or .kicad_sch text).")
    parser.add_argument("--export", choices=["manim", "raw"], default="raw", help="Output wrapper format.")
    parser.add_argument("--output", default="-", help="Output file path, or '-' for stdout.")
    parser.add_argument("--scale-factor", type=float, default=sf_default, help="KiCad units per cm in circuitikz output.")
    args = parser.parse_args()

    path = args.path
    if not path:
        parser.error("missing schematic path (example: python import_kicad_to_circuitikz.py /path/to/schematic.sch)")

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()

    # Auto-detect file format: KiCad 10+ uses s-expressions starting with '(kicad_sch'.
    stripped = text.lstrip()
    if stripped.startswith("(kicad_sch"):
        latexoutput = _import_kicad10(text, sf=args.scale_factor)
    else:
        latexoutput = _import_kicad_legacy(text.splitlines(True), sf=args.scale_factor)
                
#========================================================================
# export into circuittikz format here                    
#========================================================================

    out_lines = []
    if args.export == "raw":
        out_lines.append(r"\begin{circuitikz}")
        for row in latexoutput:
            out_lines.append(r"  {}".format(row))
        out_lines.append(r"\end{circuitikz}")
    elif args.export == "manim":
        out_lines.append("        circuit = MathTex(")
        for row in latexoutput:
            out_lines.append("            r\"{}\",".format(row))
        out_lines.append(
            '''
            stroke_width=4, 
            fill_opacity=0,
            stroke_opacity=1,
            tex_environment="circuitikz",
            tex_template=template,
            )'''
        )

    out_text = "\n".join(out_lines) + "\n"
    if args.output == "-" or args.output == "":
        print(out_text, end="")
    else:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(out_text)


if __name__ == "__main__":
    main()
