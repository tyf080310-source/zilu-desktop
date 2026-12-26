"""Build a single-file executable and the Windows installer from a clean tree."""
from pathlib import Path
import os
import sys
import subprocess
import hashlib
import argparse
import struct
import shutil

root = Path(__file__).resolve().parents[1]
here = root / 'packaging'
csc = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
ico = root / 'umbrella.ico'

def run(*args):
    subprocess.run(args, cwd=root, check=True)

def compile_cs(name, dest, *resources):
    target = 'exe' if name == 'Validate' else 'winexe'
    run(csc, '/nologo', '/codepage:65001', '/platform:x64', '/target:'+target,
        '/win32icon:'+str(ico), '/out:'+str(dest), *resources, here/(name+'.cs'))

def build(output, installer_only=False):
    output.mkdir(exist_ok=True,parents=True)
    dist=output/'dist'
    dist.mkdir(exist_ok=True)
    app,setup=dist/'自律.exe',dist/'自律安装包.exe'
    if not installer_only:
        run(sys.executable, '-m', 'PyInstaller', '--noconfirm', '--workpath',
            output/'obj', '--distpath', dist, root/'自律.spec')
    # Installer image comes from the same 256px PNG entry used by Explorer.
    raw=ico.read_bytes()
    count=struct.unpack_from('<H',raw,4)[0]
    size,start=next(struct.unpack_from('<II',raw,p+8) for p in range(6,6+16*count,16)
                    if raw[p:p+2]==b'\x00\x00')
    art=output/'umbrella.png'
    art.write_bytes(raw[start:start+size])
    remove=output/'Remove.exe'
    check=output/'Validate.exe'
    compile_cs('Remove', remove)
    compile_cs('Setup',setup,'/resource:'+str(app)+',app',
               '/resource:'+str(remove)+',remove','/resource:'+str(art)+',art')
    compile_cs('Validate',check)
    run(check,setup)
    shutil.copyfile(here/'使用说明.txt',dist/'使用说明.txt')
    (dist/'SHA256.txt').write_text(''.join(
        hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in (app,setup)
    ),encoding='utf-8-sig')

if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--out',type=Path,required=True)
    args.add_argument('--installer-only',action='store_true')
    opts=args.parse_args()
    build(opts.out.resolve(),opts.installer_only)
