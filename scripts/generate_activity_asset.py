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
    """One transparent ribbon, rendered offline. Motion encodes activity only."""
    width, height = 800, 50
    palette = [(0, 0, 0), (49, 164, 152), (102, 198, 183), (88, 154, 175),
               (135, 172, 206), (202, 164, 104), (234, 181, 100), (243, 204, 139)]
    rng = random.Random(21)
    dust = [(rng.randrange(30, width-30), rng.uniform(-14, 14)) for _ in range(64)]

    def wave(x):
        u = x / width
        return height/2 + 8*math.sin(math.tau*u+.6) + 2*math.cos(13*u+1)

    def frame(t=None):
        image = Image.new('P', (width, height))
        image.putpalette([c for rgb in palette for c in rgb] + [0]*(768-3*len(palette)))
        pen = ImageDraw.Draw(image)
        for s in (-8, -5, -3, 3, 6, 8, 0):
            for x in range(12, width-12):
                u = x/width
                if s and (x+s) % 5 == 0:
                    continue
                y = wave(x) + s*math.sin(math.pi*u)*(.75*math.sin(12*u+s*.05)+.46*math.cos(15*u+1))
                tone = (2 if s else 1) if u < .59 else (4 if s else 3) if u < .82 else 5
                pen.line((x, round(y), x, round(y)+(not s)), fill=tone)
        for x, offset in dust:
            pen.point((x, round(wave(x)+offset)), fill=4 if offset < 0 else 2)
        for x, size in [(181, 4), (513, 3), (682, 6)]:
            y = round(wave(x))
            pen.polygon([(x-2*size,y),(x-2,y-1),(x,y-size),(x+2,y-1),(x+2*size,y),
                         (x+2,y+1),(x,y+size),(x-2,y+1)],fill=6 if x>600 else 1)
        if t is not None:
            for offset in (0, .49):
                x = round(((t+offset)%1)*(width+108))-24
                for i in range(68):
                    xx = x-i
                    if 12 <= xx < width-12:
                        y = round(wave(xx))
                        r = 3 if i<6 else 2 if i<20 else 1
                        pen.line((xx, y-r, xx, y+r), fill=(7 if i<6 else 6) if not offset else 2)
        return image

    frame().save(still, transparency=0)
    frames = [frame(i/60) for i in range(60)]
    frames[0].save(animation, save_all=True, append_images=frames[1:], duration=70,
                   loop=0, transparency=0, disposal=2, optimize=False, palette=frames[0].getpalette())


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--masthead',action='store_true',help='Generate just the static header PNG')
    mode.add_argument('--static-frame',type=Path,help='Generate an animated galaxy and its matching PNG')
    mode.add_argument('--starflow',type=Path,help='Generate a starflow GIF paired with this still PNG')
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
