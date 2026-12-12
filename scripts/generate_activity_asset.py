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
    """A moonlit crossing. Authoring only, with one global palette per loop.

    Water, the curved sails and the flight of the lights share an integer
    cycle. The inlet at left blends into the native, editable CardKit label.
    Nothing moves by advancing a percentage or making timer-driven writes.
    """
    import numpy as np

    w, h, horizon = 960, 116, 79
    moon_x, moon_y = 726, 41
    ink = (14, 38, 57)
    outputs = {mode: animation.with_name(f"{animation.stem}-{mode}.{ext}") for mode, ext in
               (("tool", "gif"), ("write", "gif"), ("pause", "png"), ("error", "png"))}
    for path in [animation, still, *outputs.values()]:
        if path.exists():
            raise FileExistsError(path)
    rng = random.Random(1221)
    y, x = np.ogrid[:h, :w]

    def mix(a, b, weight):
        k = np.clip(weight, 0, 1)[..., None]
        return np.array(a)*(1-k) + np.array(b)*k

    def wash(c):
        return Image.fromarray(np.clip(c, 0, 255).astype('uint8'))

    def landscape(mode):
        sky = mix((12, 36, 59), (55, 136, 153), (y / horizon)**1.8)
        sky = mix(sky, (255, 178, 115) if mode == 'error' else (255, 212, 154),
                  np.exp(-((x-moon_x)/180)**2 - ((y-68)/49)**2)*.92)
        # A little scattered light above the water and hand-cut mountain ridges.
        sky = mix(sky, (255, 230, 179), .58*np.exp(-((x-moon_x)**2 + (y-moon_y)**2)/1350))
        pic = wash(sky)
        draw = ImageDraw.Draw(pic)
        draw.ellipse((moon_x-21, moon_y-21, moon_x+21, moon_y+21), fill=(255, 239, 193))
        r = random.Random(509)
        for _ in range(132):
            u, v = r.randrange(90, w), r.randrange(1, 56)
            if abs(u-moon_x) > 70 and v < 35+9*math.sin(u/75):
                draw.point((u, v), fill=r.choice(['#e5e5bf', '#6d9eac', '#457588']))
        for i in range(27):
            u, v = r.randrange(495, 850), r.randrange(38, 67)
            draw.line((u, v, u+r.randrange(6, 63), v), fill='#f6da9f' if abs(u-moon_x)<49 else '#8db2ac')
        for layer, (height, color, mist) in enumerate([
                ([57, 34, 52, 33, 56, 39, 57, 44, 55, 64, 58, 67, 53, 63, 38, 44, 38], (49, 106, 131), (148, 185, 173)),
                ([63, 58, 51, 61, 46, 55, 63, 53, 67, 56, 68, 72, 75, 65, 60, 40, 46], (22, 81, 108), (80, 154, 156)),
                ([52, 28, 41, 19, 59, 52, 62, 73, 72, 79, 87, 87, 87, 76, 68, 64, 34], (14, 55, 82), (36, 114, 129)),
                ([36, 49, 30, 51, 57, 70, 76, 82, 85, 98, 94, 95, 96, 80, 76, 61, 53], (10, 37, 56), (13, 66, 80))]):
            line = np.interp(x, np.linspace(0, w, len(height)), height)
            for period, amp in ((38, 7), (15, 3.8), (5, 1.9), (2, 1)):
                points = np.arange(0, w+period, period)
                line += np.interp(x, points, [r.uniform(-amp, amp) for _ in points])
            if layer >= 2:
                for _ in range(140):
                    u = r.randrange(45, w)
                    if 395 < u < 849:
                        continue
                    v = line[0, u]
                    size = r.randrange(4, 21) * (.7 if layer == 2 else 1)
                    for k in (.0, .2, .33):
                        top = v-size*(1-k)
                        dx = size*(.085+.32*k)
                        draw.polygon([(u, top), (u-dx, top+size*.65), (u+dx, top+size*.65)], fill=color)
            ridge = mix(color, mist, ((y-36)/44).clip(0, 1)**2)
            pic = wash(np.where((y>line)[..., None], ridge, np.asarray(pic)))
            draw = ImageDraw.Draw(pic)
        lake = mix((40, 137, 150), (10, 45, 72), ((y-horizon)/37).clip(0, 1)**.61)
        lake = mix(lake, (255, 198, 116), .85*np.exp(-((x-moon_x)/(24+1.1*(y-horizon).clip(0)))**2
                   - ((y-horizon)/25)**2))
        lake = mix(lake, (7, 32, 53), .84*np.exp(-((x-90)/255)**2))
        pic = wash(np.where((y>=horizon)[..., None], lake, np.asarray(pic)))
        draw = ImageDraw.Draw(pic)
        for _ in range(330):
            u, v = r.randrange(w), r.randrange(horizon, h)
            c = pic.getpixel((u, v))
            strength = r.uniform(.73, 1.33)
            draw.line((u, v, u+r.randrange(3, 62), v), fill=tuple(min(255, int(k*strength)) for k in c))
        # A dark bank in the foreground frames the open passage.
        for u in range(w):
            v = int(87+u*.13+math.sin(u/37)*5) if u<350 else int(91+(w-u)*.16+math.cos(u/18)*3)
            if v<h:
                draw.line((u, v, u, h), fill='#0b2940')
        fade = (x/225).clip(0, 1)
        return wash(mix(ink, np.asarray(pic), fade*fade*(3-2*fade)))

    glints = [(rng.randrange(246, w), rng.randrange(81, h), rng.randrange(5, 43),
               rng.random()) for _ in range(47)]
    sparkle = [(272, 14), (439, 31), (566, 17), (823, 27), (386, 21)]

    def paint(base, mode, t):
        a = math.tau*t
        pic = base.copy()
        draw = ImageDraw.Draw(pic)
        for i, (u, v, length, offset) in enumerate(glints):
            p = math.tau*offset + a
            u += 13*math.sin(p)
            if abs(u-moon_x) > 59:
                draw.line((u, v, u+length*(.61+.38*math.cos(p)), v), fill='#50b8b3' if i%3 else '#388b9e')
        for i in range(24):
            u = moon_x+(6+i*.8)*math.sin(i*12.7+a)
            v = horizon+1+i*1.37
            r = (1+.75*math.cos(i*3-a))*(14-i*.42)
            draw.line((u-r, v, u+r, v), fill='#fff2bb' if i<11 else '#ffcb81')
        for i, (u, v) in enumerate(sparkle):
            r = round(1.5+1.5*math.cos(a+i*2))
            draw.line((u-r, v, u+r, v), fill='#ffdc90')
            draw.line((u, v-r, u, v+r), fill='#ffedc7')
        if mode in ('wait', 'tool', 'write'):
            for i in range(2 if mode == 'tool' else 1):
                f = (t+.5*i+.09)%1
                arc = math.sin(math.pi*f)
                if arc > .05:
                    for j in range(38):
                        s = max(0, f-j*.003)
                        u, v = 288+537*s, 59-37*math.sin(math.pi*s)+4*i
                        b = arc*(1-j/38)
                        color = tuple(round(c*(1-b)+k*b) for c, k in
                                      zip(pic.getpixel((int(u), int(v))), (255, 220, 136)))
                        draw.line((u, v, u+2, v), fill=color)
                    u, v = 288+537*f, 59-37*arc+4*i
                    r = 4*arc
                    draw.polygon([(u-r*1.8, v), (u-1, v-1), (u, v-r), (u+1, v-1),
                                  (u+r*1.8, v), (u+1, v+1), (u, v+r), (u-1, v+1)], fill='#fff0b7')
        # A single sail sits on the waterline. Its reflected light bends
        # with the waves. Only a live tool call makes the long, forked wake.
        cx = {'tool': 518, 'write': 589, 'done': 655}.get(mode, 456)
        cx += {'tool': 35, 'write': 16, 'wait': 7}.get(mode, 0)*math.sin(a)
        cy = 95+1.6*math.sin(a*2+.3)
        for i in range(8):
            u = cx+7*math.sin(i*13+a*2)
            v = cy+4+2*i
            draw.line((u-14+i, v, u+17-i, v), fill=['#ffcc74', '#e39e56', '#61aaab'][min(i//2, 2)])
        for j in range(2):
            length = 268 if mode=='tool' else 122
            path = [(cx-30-i, cy+2+(i/length)*(7+6*j)+1.2*math.sin(i*.065-a*2+j))
                    for i in range(length)]
            draw.line(path, fill='#6de4d5' if j else '#97e7d7')
            idx = int((t+j*.5)%1*(length-30))
            draw.line(path[idx:idx+30], fill='#fff1be')
        def shape(points, color):
            draw.polygon([(round(cx+u), round(cy+v)) for u, v in points], fill=color)
        drift = 2*math.sin(a)
        shape([(-36,-5), (36,-7), (23,2), (-22,2)], '#11243a')
        shape([(-36,-6), (36,-8), (30,-4), (-25,-3)], '#ffbd62')
        shape([(-5,-7), (-5,-54), (-3,-53), (-3,-7)], '#fff3cc')
        shape([(-4,-52), (-24,-49+drift), (-4,-46)], '#ff8653')
        shape([(-2,-49), (19+drift,-29), (25,-11), (-2,-9)], '#ffe4a0')
        shape([(0,-46), (6+drift,-25), (0,-10), (25,-11), (19+drift,-29)], '#ffab4d')
        shape([(-8,-38), (-30,-12), (-8,-10)], '#fff2cc')
        shape([(-8,-38), (-8,-10), (-16,-11)], '#f6bf76')
        return pic

    for mode, target, count in (('done', still, 1), ('pause', outputs['pause'], 1),
                                ('error', outputs['error'], 1), ('wait', animation, 112),
                                ('tool', outputs['tool'], 88), ('write', outputs['write'], 120)):
        base = landscape(mode)
        first = paint(base, mode, 0)
        if count == 1:
            first.save(target)
            continue
        palette = first.quantize(colors=254)
        frames = [paint(base, mode, i/count).quantize(palette=palette, dither=Image.Dither.NONE)
                  for i in range(count)]
        frames[0].save(target, save_all=True, append_images=frames[1:], duration=50,
                       loop=0, disposal=1, optimize=True, palette=palette.getpalette())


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
