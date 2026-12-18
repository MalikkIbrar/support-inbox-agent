"""Build docs/demo.gif from the frames written by capture.cjs (FRAMES_DIR). Needs Pillow."""
import glob
import sys

from PIL import Image

frames_dir, out = sys.argv[1], sys.argv[2]
files = sorted(glob.glob(f"{frames_dir}/f*.png"))
imgs = [Image.open(f).convert("RGB") for f in files]
w = 900
imgs = [im.resize((w, int(im.height * w / im.width)), Image.LANCZOS).quantize(colors=96, method=Image.MEDIANCUT) for im in imgs]
imgs[0].save(out, save_all=True, append_images=imgs[1:], duration=350, loop=0, optimize=True)
print(len(imgs), "frames ->", out)
