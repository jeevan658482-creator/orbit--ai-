from PyInstaller.utils.win32.versioninfo import VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct, VarFileInfo, VarStruct
from pathlib import Path
import importlib.metadata as metadata
import sys
import tomllib
from PIL import Image, ImageDraw

root = Path(SPECPATH).parent
out = root / 'build'
out.mkdir(exist_ok=True)
version = tomllib.loads((root / 'pyproject.toml').read_text('utf8'))['project']['version']
numbers = tuple(map(int, version.split('.'))) + (0,)
icon = out / 'Orbit.ico'
im = Image.new('RGBA', (256, 256))
draw = ImageDraw.Draw(im)
draw.rounded_rectangle((0, 0, 255, 255), 64, '#17192c')
draw.ellipse((46, 46, 210, 210), outline='#aa96ff', width=23)
draw.ellipse((163, 29, 226, 92), fill='#67f3ce')
im.save(icon)
fields = dict(FileDescription='Orbit - Think with Orbit. Act with Pop.',
              ProductName='Orbit', OriginalFilename='Orbit.exe',
              FileVersion=version, ProductVersion=version)
info = VSVersionInfo(ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable('040904B0', [StringStruct(k,v) for k,v in fields.items()])]),
          VarFileInfo([VarStruct('Translation', [1033,1200])])])
data = [(str(root/'LICENSE'), '.'), (str(icon), '.'),
        (str(Path(sys.base_prefix)/'LICENSE.txt'), 'licenses/python')]
data.append((str(root/'installer'/'licenses'), 'licenses'))
notices = ['Orbit dynamically links Qt and PySide6 under LGPL v3.',
           'License texts are in licenses. Qt sources: https://download.qt.io/archive/qt/',
           'PySide sources: https://download.qt.io/official_releases/QtForPython/',
           'The LGPL permits library replacement and debugging modifications.']
for package in metadata.distributions():
    name = package.name
    if name.lower() in {'pip','setuptools','pyinstaller-hooks-contrib','altgraph','pefile','pywin32-ctypes',
                        'mouseinfo','pyside6_pdf','pyside6_webengine'}:
        continue
    notices.append(f'{name} {package.version}  {package.metadata.get("License-Expression") or package.metadata.get("License","")} ')
    for f in package.files or ():
        if (('.dist-info/licenses/' in str(f)) or
                f.name.lower().startswith(('license','licence','copying','notice','thirdpartynotice'))
                and f.suffix in ('','.txt','.md','.rst','.python')):
            data.append((str(package.locate_file(f)), 'licenses/'+name+'/'+str(f.parent).replace('..','_')))
(out/'ThirdParty.txt').write_text('\n'.join(notices), encoding='utf8')
data.append((str(out/'ThirdParty.txt'), '.'))
a = Analysis([str(root/'main.py')], pathex=[str(root)], datas=data,
             excludes=['mouseinfo','tkinter','pytest','PySide6.QtWebEngineCore','PySide6.QtPdf','faster_whisper'])
# Qt hooks auto-collect optional image readers, virtual keyboard and test speech.
unused = {'qpdf.dll','qt6pdf.dll','qtvirtualkeyboardplugin.dll','qt6virtualkeyboard.dll',
          'qtexttospeech_mock.dll'}
a.binaries = [entry for entry in a.binaries if Path(entry[0]).name.lower() not in unused]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Orbit', console=False,
          icon=str(icon), version=info, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='Orbit', upx=False)
