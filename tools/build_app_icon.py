"""Convert the approved transparent logo into Windows application icon sizes."""
from pathlib import Path

from PIL import Image


base = Path(__file__).resolve().parents[1]
source = base/'design/opossum-wave-rpg-v1.png'
output = base/'assets'
output.mkdir(exist_ok=True)
logo = Image.open(source).convert('RGBA')
mask = logo.getchannel('A').point(lambda value: 255 if value > 16 else 0)
bounds = mask.getbbox()
if bounds is None:
    raise ValueError('The selected logo contains no visible artwork.')
logo = logo.crop(bounds)
logo.thumbnail((448, 448), Image.Resampling.LANCZOS)
canvas = Image.new('RGBA', (512, 512), (0, 0, 0, 0))
canvas.alpha_composite(logo, ((512-logo.width)//2, (512-logo.height)//2))
canvas.resize((256, 256), Image.Resampling.LANCZOS).save(output/'app.png')
canvas.save(output/'app.ico', format='ICO', sizes=[(size, size) for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
print('Created app.png and a nine-size app.ico from', source.name)
