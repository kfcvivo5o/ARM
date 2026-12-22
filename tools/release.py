"""Offline publisher. Never pushes to GitHub. Store the encrypted key outside ARM."""
import argparse
import getpass
import json
import sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as ser

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from collector import updates as u

def signed(key,source,item):
    body=json.dumps(item,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    data=json.dumps(dict(data=u.encode(body),sig=u.encode(key.sign(body))),indent=2).encode()+b'\n'
    assert u.verify(data,source)==item
    return data

def channel_for(repo,branch,key):
    return dict(repository=repo,branch=branch,public_key=u.encode(key.public_key().public_bytes_raw()))

def publish(root,key,repo=None,branch='main',app=None,pt=None,box=None,summary=''):
    path=root/'arm-feed.json'
    config=root/'update-channel.json'
    old=u.channel(root)
    if old and repo and (repo!=old['repository'] or branch!=old['branch']):
        raise ValueError('该目录已绑定其他更新源')
    if not old and not repo:raise ValueError('请先绑定仓库')
    source=old or channel_for(repo,branch,key)
    u.validate_channel(source)
    if source['public_key']!=u.encode(key.public_key().public_bytes_raw()):
        raise ValueError('签名密钥与已绑定公钥不一致')
    if old and not path.exists():
        raise ValueError('缺少原清单，请在最新仓库副本中操作')
    prev=u.verify(path.read_bytes(),source) if path.exists() else None
    if prev and repo:raise ValueError('已绑定，后续请运行 sign')
    if not prev:
        item=dict(schema=1,repository=repo,serial=1,app=u.VERSION,pt=1,box=list(u.DEFAULT),summary=summary)
    else:
        item={**prev,'serial':prev['serial']+1,'summary':summary}
        if app is not None:
            if u.version(app)<=u.version(prev['app']):raise ValueError('应用版本需要递增')
            if app!=u.VERSION:raise ValueError('请先更新 collector/updates.py 中的 VERSION')
            item['app']=app
        if box is not None:
            if pt is None or pt<=prev['pt']:raise ValueError('资源版本需要递增')
            item.update(box=box,pt=pt)
        elif pt is not None or not app:raise ValueError('请指定新版本，或同时传入 --pt 和 --box')
    data=signed(key,source,item)
    if not old:u.atomic(config,(json.dumps(source,indent=2)+'\n').encode())
    u.atomic(path,data)
    return item

def main():
    par=argparse.ArgumentParser(description=__doc__)
    sub=par.add_subparsers(dest='action',required=True)
    for name in ('bind','sign','verify'):
        cmd=sub.add_parser(name)
        if name=='verify':continue
        cmd.add_argument('--key',required=True,type=Path)
        cmd.add_argument('--summary',default='')
        if name=='bind':
            cmd.add_argument('repo')
            cmd.add_argument('--branch',default='main')
        else:
            cmd.add_argument('--app')
            cmd.add_argument('--pt',type=int)
            cmd.add_argument('--box',type=int,nargs=4)
    args=par.parse_args()
    if args.action=='verify':
        source=u.channel(ROOT)
        if not source:raise ValueError('尚未绑定')
        print(u.verify((ROOT/'arm-feed.json').read_bytes(),source))
        return
    path=args.key.expanduser().resolve()
    if path.is_relative_to(ROOT):raise ValueError('私钥必须保存在项目目录之外')
    if args.action=='bind' and not path.exists():
        if u.channel(ROOT):raise ValueError('已经绑定，请使用原密钥')
        password=getpass.getpass('新密钥口令（至少 12 个字符） ')
        if len(password)<12 or password!=getpass.getpass('再次输入 '):raise ValueError('口令太短或两次输入不一致')
        key=Ed25519PrivateKey.generate()
        data=key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.BestAvailableEncryption(password.encode()))
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('xb') as out:out.write(data)
    else:
        key=ser.load_pem_private_key(path.read_bytes(),password=getpass.getpass('密钥口令 ').encode())
    if not isinstance(key,Ed25519PrivateKey):raise ValueError('需要 Ed25519 密钥')
    options=vars(args)
    for opt in ('action','key'):options.pop(opt)
    print(publish(ROOT,key,**options))
    print('本地清单已验签，没有上传文件。')

if __name__=='__main__':main()

