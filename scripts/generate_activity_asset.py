"""Offline authoring recipe for the original GIF (Pillow is build-only)."""
import argparse
import hashlib
import math
import random
from pathlib import Path
from PIL import Image, ImageDraw

def generate(target):
    """Four soft satellite lights; one 2.24 s orbit, transparent at any theme.

    Palette indices carry coverage instead of a white matte, so the small icon
    has no pale rectangular background in dark mode. Pillow stays build-only.
    """
    frames=[]
    for n in range(32):
        frame=Image.new('P',(80,80),0)
        colors=[(0,0,0)]+[(round(158-96*i/15),round(186-70*i/15),round(172-70*i/15)) for i in range(16)]
        frame.putpalette([c for rgb in colors for c in rgb]+[0,0,0]*(256-len(colors)))
        draw=ImageDraw.Draw(frame)
        for i in range(4):
            angle=2*math.pi*(n/32+i/4)
            pulse=.5+.5*math.cos(2*math.pi*(n/32-i/4))
            x,y=40+22*math.cos(angle),40+22*math.sin(angle)
            radius=5+2*pulse
            draw.ellipse((x-radius,y-radius,x+radius,y+radius),fill=3+round(13*pulse))
        # A steady centre makes this feel like activity, not completion progress.
        draw.ellipse((36,36,44,44),fill=12)
        frames.append(frame)
    frames[0].save(target,save_all=True,append_images=frames[1:],duration=70,
                   loop=0,transparency=0,disposal=2,optimize=False)

def generate_galaxy(animation, still):
    """A ringed foreground planet and a tilted spiral behind it share one seamless orbit."""
    size = (336, 50)
    scale = 3
    background = (29, 59, 53)
    mint, gold, pearl = (139, 220, 202), (251, 199, 126), (255, 246, 206)

    def blend(start, end, amount):
        return tuple(round(a + (b - a) * amount) for a, b in zip(start, end))

    colors = [background]
    for ink in (mint, gold, pearl, (168, 186, 210), (169, 125, 83)):
        colors.extend(blend(background, ink, level / 30) for level in range(1, 31))
    palette = Image.new("P", (1, 1))
    palette.putpalette([value for color in colors for value in color] + [0] * (768 - 3 * len(colors)))

    def disk(radius, angle):
        x = radius * math.cos(angle)
        return 202 + x, 24 + .235 * radius * math.sin(angle) - .096 * x

    def ring(angle, radius=1):
        x = 28 * radius * math.cos(angle)
        return x, 6.3 * radius * math.sin(angle) - .28 * x

    rng = random.Random(37)
    sky_stars = [(rng.uniform(8, 328), rng.uniform(5, 45), rng.uniform(.5, 1), rng.random())
                 for _ in range(20)]
    # Fixed dust along the spiral prevents random sparkle between frames.
    dust = [(rng.uniform(12, 80), rng.gauss(0, .13), rng.uniform(.45, .95)) for _ in range(62)]
    angles = [math.tau * i / 96 for i in range(97)]

    # Render the light direction and atmospheric bands once in planet-local coordinates.
    planet_radius = 12
    diameter = 2 * planet_radius * scale + 1
    surface = Image.new("RGBA", (diameter, diameter))
    for py in range(diameter):
        for px in range(diameter):
            nx, ny = (px / scale - planet_radius) / planet_radius, (py / scale - planet_radius) / planet_radius
            depth = 1 - nx * nx - ny * ny
            if depth < 0:
                continue
            nz = math.sqrt(depth)
            light = max(0, .57 * nx - .48 * ny + .67 * nz)
            stripes = .06 * math.sin(15 * (ny + .20 * nx) + .65 * nz)
            base = blend((50, 69, 60), (245, 181, 104), min(1, max(0, light + stripes)))
            rim = max(0, nx - .55 * ny) * (1 - nz) ** 3
            surface.putpixel((px, py), (*blend(base, pearl, min(1, rim)), 255))

    def make_frame(fraction):
        turn = math.tau * fraction
        canvas = Image.new("RGB", tuple(v * scale for v in size), background)
        draw = ImageDraw.Draw(canvas)

        def coords(points):
            return [(round(x * scale), round(y * scale)) for x, y in points]

        def line(points, ink, width):
            draw.line(coords(points), fill=ink, width=max(1, round(width * scale)))

        def dot(x, y, radius, ink):
            draw.ellipse(coords([(x - radius, y - radius), (x + radius, y + radius)]), fill=ink)

        def glint(x, y, radius, ink):
            tips = [(0, -1), (.18, -.18), (.74, 0), (.18, .18), (0, 1),
                    (-.18, .18), (-.74, 0), (-.18, -.18)]
            draw.polygon(coords([(x + a * radius, y + b * radius) for a, b in tips]), fill=ink)

        for x, y, radius, phase in sky_stars:
            dot(x, y, radius, blend(background, mint, .36 + .12 * math.cos(turn + math.tau * phase)))
        for x, y, radius in [(27, 15, 2.8), (124, 9, 2.1), (309, 31, 3.1)]:
            glint(x, y, radius, blend(background, pearl, .64))

        # A broad luminous band survives reduction to chat-column width.
        for shell in range(32, 0, -1):
            r = 2.5 * shell
            ink = blend(background, mint, .32 * (1 - shell / 33) ** 1.12)
            draw.polygon(coords([disk(r, a) for a in angles]), fill=ink)
        for arm in (0, math.pi):
            angle = arm + turn / 2
            def spiral(r, offset=0):
                return disk(r, angle + offset + 2.3 * math.log(r / 8))
            for offset, width, color, strength in [(-.08, 3.8, mint, .28), (0, 2.1, mint, .83),
                                                   (.10, .9, pearl, .69)]:
                line([spiral(r, offset) for r in range(6, 81)], blend(background, color, strength), width)
            for r, offset, radius in dust:
                dot(*spiral(r, offset), radius, blend(background, pearl, .68))
        for radius, strength in [(6.5, .4), (4.2, .7), (2.4, .92)]:
            dot(202, 24, radius, blend(background, gold, strength))
        glint(202, 24, 7, pearl)

        # The far half of the ring passes behind the globe; the near half crosses the lit surface.
        cx, cy = 78 + 5 * math.cos(turn), 26 + 1.4 * math.sin(turn)
        def ring_path(samples, radius=1):
            return [(cx + x, cy + y) for x, y in (ring(a, radius) for a in samples)]
        line(ring_path(angles), blend(background, gold, .64), 2.4)
        canvas.paste(surface, (round((cx - planet_radius) * scale), round((cy - planet_radius) * scale)), surface)
        near = angles[:49]
        line(ring_path(near), blend(background, gold, .95), 2.5)
        line(ring_path(near, 1.12), blend(background, pearl, .8), .8)
        moon_angle = turn + .82
        dot(cx + 38 * math.cos(moon_angle), cy + 12 * math.sin(moon_angle), 1.8, mint)

        thumbnail = canvas.resize(size, Image.Resampling.LANCZOS)
        return thumbnail.quantize(palette=palette, dither=Image.Dither.NONE)

    first = make_frame(0)
    first.save(still, transparency=0, optimize=True)
    if animation is not None:
        frames = [make_frame(i / 96) for i in range(1, 96)]
        # Every frame already uses this palette; write its table once for the whole loop.
        first.save(animation, save_all=True, append_images=frames, duration=80, loop=0,
                   transparency=0, disposal=2, optimize=False, palette=first.getpalette())



def generate_starflow(animation, still):
    """Author a set of transparent 2x ribbons. All curves share the same endpoints.

    The short strokes and glints work on both dark and light card surfaces.
    Motion follows a closed time cycle, never representing a percentage.
    """
    w, h = 864, 60
    outputs = {mode: animation.with_name(f"{animation.stem}-{mode}.{ext}") for mode, ext in
               (("tool", "gif"), ("write", "gif"), ("pause", "png"), ("error", "png"))}
    for path in [animation, still, *outputs.values()]:
        if path.exists():
            raise FileExistsError(path)
    palette = [(0, 0, 0), (37, 132, 143), (39, 167, 162), (96, 206, 187),
               (135, 231, 208), (76, 134, 178), (122, 164, 213), (166, 181, 222),
               (196, 135, 59), (237, 171, 76), (255, 216, 139), (255, 242, 199),
               (197, 92, 77), (234, 129, 95), (246, 169, 126), (56, 152, 171)]
    rng = random.Random(328)
    dust = [(rng.uniform(.10, .91), rng.uniform(-17, 17), rng.random()) for _ in range(80)]

    def wave(u, strand=0, breath=0):
        bell = math.sin(math.pi*u)
        return h/2 + bell * (math.sin(6.8*u-.6)*6 +
                              strand*(9+breath)*math.sin(10*u+.45))

    def frame(mode, t=0):
        im = Image.new("P", (w, h), 0)
        im.putpalette([v for rgb in palette for v in rgb] + [0]*(768-3*len(palette)))
        draw = ImageDraw.Draw(im)
        pulse = (1-math.cos(math.tau*t))/2
        breath = 3*pulse if mode == "wait" else 0
        warm = 12 if mode == "error" else 8
        active = mode in {"wait", "tool", "write"}

        def coord(u, lane=0):
            return round(6+(w-12)*u), round(wave(u, lane, breath))

        def glint(u, r, lane=0, tint=8):
            x, y = coord(u, lane)
            for i in range(-r, r+1):
                half = round(1.45*r*(1-(abs(i)/r)**.5)**2)
                draw.line((x-half, y+i, x+half, y+i), fill=tint+1 if abs(i) < r*.7 else tint)
            core = min(3, (r+1)//2)
            draw.ellipse((x-core,y-core,x+core,y+core),fill=tint+2)

        # Detached dust, then three woven filaments in cool and warm ink.
        for u, offset, seed in dust:
            x, y = coord(u)
            y += round(offset + (2*math.sin(math.tau*(seed+t)) if active else 0))
            draw.point((x, y), fill=6 if seed < .5 else 2)
            if seed > .86:
                draw.line((x-1,y,x+1,y), fill=warm+1)
        for lane in (-1, 1, 0):
            for i in range(w-12):
                u = i/(w-12)
                if lane and (i % 6 == 0 or u < .07 or u > .95):
                    continue
                x, y = coord(u, lane)
                color = ((1, 3, 2) if u < .43 else (5, 7, 6) if u < .72 else
                         (warm, warm+2, warm+1))[lane+1]
                if lane == 0:
                    color = 2 if u < .43 else 5 if u < .72 else warm
                draw.line((x,y-1,x,y+1) if lane == 0 else (x,y,x,y+1),fill=color)
        for u in (.016, .34, .65, .984):
            x, y = coord(u)
            draw.ellipse((x-3,y-3,x+3,y+3),fill=2 if u<.5 else warm+1)
        glint(.17, 7, -1, 1)
        glint(.79, 9, 1, warm)
        if mode == "wait":
            # A pair of light seeds converges on the breathing central star.
            for sign in (-1, 1):
                for i in range(6):
                    u = .53 + sign*(.21-.18*pulse+.011*i)
                    x, y = coord(u)
                    r = 3 if not i else 1
                    draw.ellipse((x-r,y-r,x+r,y+r),fill=3 if sign<0 else 9)
            glint(.53, 8+round(6*pulse), tint=1)
        elif mode in {"tool", "write"}:
            # Two lights hand off during tools. A single light follows the
            # writing line. Ramp the tips at the edges rather than clipping
            # a full-size star on the first or last frame.
            for offset, lane, tint in ([(0, 1, 8), (.5, -1, 1)] if mode == "tool" else [(0, 0, 1)]):
                pos = ((t+offset+.17)%1)*1.12
                length = 102 if mode == "tool" else 84
                for i in range(length):
                    u = pos-i/(w-12)
                    if .01 < u < .99:
                        x, y = coord(u,lane)
                        strength = min(1,(u-.01)*15,(.99-u)*15) * (1-i/length)**1.4
                        r = round(3.4*strength)
                        if r or i%3 == 0:
                            draw.line((x,y-r,x,y+r),fill=tint+(2 if strength>.56 else 1))
                if .01 < pos < .99:
                    scale = min(1,(pos-.01)*11,(.99-pos)*11)
                    radius = (10 if mode=="tool" else 8) * scale**2*(3-2*scale)
                    if radius >= 1:
                        glint(pos, round(radius), lane, tint)
        elif mode in {"pause","error"}:
            x,y = coord(.53)
            draw.ellipse((x-13,y-13,x+13,y+13),fill=0,outline=warm,width=3)
            if mode=="pause":
                for dx in (-4,4):
                    draw.line((x+dx,y-5,x+dx,y+5), fill=warm+1,width=3)
            else:
                draw.line((x,y-6,x,y+1),fill=warm,width=3)
                draw.ellipse((x-2,y+4,x+2,y+7),fill=warm)
        else:
            glint(.53, 11, tint=1)
        return im

    frame('done').save(still, transparency=0)
    for mode in ("pause","error"):
        frame(mode).save(outputs[mode], transparency=0)
    for mode, path, count, delay in (("wait", animation, 98, 40), ("tool", outputs["tool"], 80, 40),
                                      ("write", outputs["write"], 108, 40)):
        frames = [frame(mode, i/count) for i in range(count)]
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=delay,
                       loop=0, transparency=0, disposal=2, optimize=False, palette=frames[0].getpalette())


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--masthead',action='store_true',help='Generate just the static header PNG')
    mode.add_argument('--static-frame',type=Path,help='Generate an animated galaxy and its matching PNG')
    mode.add_argument('--starflow',type=Path,help='Generate Starflow phase artwork, using this path for the final PNG')
    args=parser.parse_args()
    for output in (args.output,args.static_frame,args.starflow):
        if output and output.exists():raise FileExistsError(output)
    if args.starflow:
        generate_starflow(args.output, args.starflow)
    elif args.masthead:
        generate_galaxy(None, args.output)
    elif args.static_frame:
        generate_galaxy(args.output, args.static_frame)
    else:
        generate(args.output)
    print(hashlib.sha256(args.output.read_bytes()).hexdigest())
