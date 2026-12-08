"""List or selectively extract a GitHub GDS_logs ZIP using HTTP byte ranges.

Keeps the full archive on GitHub and checks free disk before extracting.
GitHub credentials and signed download URLs are held only in process memory.
"""
from __future__ import annotations
import argparse
from collections import OrderedDict
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import urllib.error
import urllib.request
import zipfile

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None

class RemoteZip(io.RawIOBase):
    def __init__(self,url,size):
        self.url=url;self.size=size;self.position=0;self.blocks=OrderedDict();self.block_size=1024*1024
    def seekable(self):return True
    def readable(self):return True
    def tell(self):return self.position
    def seek(self,offset,whence=0):
        self.position=offset if whence==0 else (self.position+offset if whence==1 else self.size+offset)
        if self.position<0:raise ValueError("Negative seek")
        return self.position
    def block(self,index):
        if index not in self.blocks:
            lo=index*self.block_size;hi=min(self.size-1,lo+self.block_size-1)
            req=urllib.request.Request(self.url,headers={"Range":f"bytes={lo}-{hi}","x-ms-range":f"bytes={lo}-{hi}"})
            try:
                with urllib.request.urlopen(req,timeout=60) as response:
                    if response.status!=206:raise RuntimeError("Server did not honor range request; refusing full download")
                    data=response.read(hi-lo+2)
            except urllib.error.HTTPError as error:
                raise RuntimeError(f"Artifact range request failed: HTTP {error.code}") from None
            except urllib.error.URLError:
                raise RuntimeError("Artifact range connection failed") from None
            if len(data)!=hi-lo+1:raise RuntimeError("Unexpected artifact range length")
            self.blocks[index]=data
            if len(self.blocks)>4:self.blocks.popitem(last=False)
        self.blocks.move_to_end(index)
        return self.blocks[index]
    def read(self,size=-1):
        if size<0:size=self.size-self.position
        size=min(size,max(0,self.size-self.position));result=[]
        while size:
            index,offset=divmod(self.position,self.block_size)
            data=self.block(index);take=min(size,len(data)-offset)
            if take<=0:raise RuntimeError("Artifact range made no progress")
            result.append(data[offset:offset+take]);self.position+=take;size-=take
        return b"".join(result)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",default="harkiret01/protocol-lab-asic")
    parser.add_argument("--run",required=True,type=int)
    parser.add_argument("--gh",default=shutil.which("gh") or "gh")
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--extract",action="store_true",help="otherwise write an inventory only")
    parser.add_argument("--include",action="append",default=[],help="regex against ZIP member names; repeatable")
    args=parser.parse_args()
    def gh(*command):
        result=subprocess.run([args.gh,*command],capture_output=True,text=True)
        if result.returncode:raise SystemExit("GitHub CLI request failed; check authenticated access")
        return result.stdout
    run=json.loads(gh("api",f"repos/{args.repo}/actions/runs/{args.run}"))
    artifacts=json.loads(gh("api",f"repos/{args.repo}/actions/runs/{args.run}/artifacts"))["artifacts"]
    matches=[a for a in artifacts if a["name"]=="GDS_logs" and not a["expired"]]
    if len(matches)!=1:raise SystemExit("Expected one available GDS_logs artifact")
    artifact=matches[0]
    token=gh("auth","token").strip()
    request=urllib.request.Request(f"https://api.github.com/repos/{args.repo}/actions/artifacts/{artifact['id']}/zip",
                                 headers={"Authorization":"Bearer "+token,"User-Agent":"ProtocolLab-Physical-Audit"})
    try:
        urllib.request.build_opener(NoRedirect).open(request,timeout=60)
        raise SystemExit("Expected a signed artifact redirect")
    except urllib.error.HTTPError as error:
        if error.code!=302:raise SystemExit(f"Artifact redirect failed: HTTP {error.code}") from None
        url=error.headers["Location"]
    token=None;request=None
    try:
        with urllib.request.urlopen(urllib.request.Request(url,method="HEAD"),timeout=60) as response:
            archive_size=int(response.headers["Content-Length"])
    except (urllib.error.URLError,KeyError,ValueError):
        raise SystemExit("Could not verify the artifact download size") from None
    patterns=[re.compile(p) for p in args.include]
    args.output.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(RemoteZip(url,archive_size)) as archive:
        members=[item for item in archive.infolist() if not item.is_dir()]
        selected=[item for item in members if any(p.search(item.filename) for p in patterns)]
        inventory={"run_id":args.run,"source_commit":run["head_sha"],"artifact_id":artifact["id"],
                   "artifact_compressed_bytes":archive_size,"github_reported_bytes":artifact["size_in_bytes"],"available_bytes":shutil.disk_usage(args.output).free,
                   "members":[{"path":i.filename,"bytes":i.file_size,"compressed_bytes":i.compress_size} for i in members],
                   "selected":[i.filename for i in selected],"extracted_files":{}}
        record=args.output/"inventory.json"
        record.write_text(json.dumps(inventory,indent=2)+"\n")
        print(f"Artifact {artifact['id']}: {artifact['size_in_bytes']} compressed bytes, {len(members)} files")
        print(f"Selected {len(selected)} files, {sum(i.file_size for i in selected)} uncompressed bytes; free={inventory['available_bytes']}")
        if not args.extract:return
        if not patterns:raise SystemExit("Explicit --include patterns required for extraction")
        if sum(i.file_size for i in selected)+128*1024*1024>inventory["available_bytes"]:
            raise SystemExit("Insufficient free disk for selected evidence plus128MiB reserve")
        for member in selected:
            logical=PurePosixPath(member.filename)
            if logical.is_absolute() or ".." in logical.parts or ":" in member.filename:
                raise SystemExit("Unsafe artifact member path")
            destination=(args.output/Path(*logical.parts)).resolve()
            if not destination.is_relative_to(args.output.resolve()):raise SystemExit("Artifact member escapes output")
            destination.parent.mkdir(parents=True,exist_ok=True)
            digest=hashlib.sha256()
            with archive.open(member) as src,destination.open("wb") as dst:
                while chunk:=src.read(1024*1024):digest.update(chunk);dst.write(chunk)
            inventory["extracted_files"][member.filename]=digest.hexdigest()
            record.write_text(json.dumps(inventory,indent=2)+"\n")
            print(f"Extracted {member.filename}")

if __name__=="__main__":main()
