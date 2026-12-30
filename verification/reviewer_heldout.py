#!/usr/bin/env python3
"""Reviewer-owned pulse-request/UART-response acceptance, without ISA interpretation."""
from __future__ import annotations
import argparse, hashlib, json, os, shutil, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # Repository location after publication.
PERIOD = 25.0
BIT_NS = 80 * PERIOD
RTL = ['src/project.v','src/pl_engine.v','src/pl_store.v','src/pl_ihp_sram.v','src/pl_fifo.v','src/pl_host.v']

def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def expected_edges(byte, start):
    levels = [0] + [(byte >> n) & 1 for n in range(8)] + [1]
    previous = 1
    edges = []
    for n, level in enumerate(levels):
        if level != previous: edges.append((start + n * BIT_NS, level))
        previous = level
    return edges

def check_case(c):
    errors=[]
    def require(condition, message):
        if not condition: errors.append(message)
    require(bool(c['states']), 'no external observations')
    if not c['states']: return errors
    states=c['states']; requests=c['requests']
    require(all((oe & ~2)==0 for t,pins,oe,uo in states), 'drove unowned/request pin')
    require((states[0][1]&2)!=0, 'TX not initially idle high')
    edges=[];previous=(states[0][1]>>1)&1
    for t,pins,oe,uo in states[1:]:
        value=(pins>>1)&1
        if value!=previous: edges.append((t,value));previous=value
    status=c.get('status')
    require(status is not None, 'no post-exchange host status')
    if status is None:return errors
    require(not(status&1),'engine did not finish')
    require(states[-1][2]==0,'outputs not released at observation end')
    if c['mode']==0:
        require(len(requests)==16,'peer did not emit eight complete request pulses')
        if len(requests)!=16:return errors
        for n in range(8):
            rise,fall=requests[2*n:2*n+2]
            want=80 if (c['byte']>>(7-n))&1 else 40
            require(rise[1]==1 and fall[1]==0,'peer edge polarity wrong')
            require(abs(fall[0]-rise[0]-want*PERIOD)<0.01,'peer high duration wrong')
            if n:require(abs(rise[0]-requests[2*n-1][0]-40*PERIOD)<0.01,'peer low gap wrong')
        phase=(requests[0][0]-12.5)%PERIOD
        require(abs(phase-c['phase'])<0.01,'peer launch phase wrong')
        require(status>>24==0,'normal exchange faulted')
        require(bool(edges),'response is missing')
        if not edges:return errors
        start=edges[0][0];latency=(start-requests[-1][0])/PERIOD
        require(edges[0][1]==0,'response does not start with falling edge')
        require(20<=latency<=128,'response start outside 20..128 clocks')
        wanted=expected_edges(c['byte']^0xa5,start)
        require(len(edges)==len(wanted),'wrong number of UART transitions or extra response')
        for observed,expected in zip(edges,wanted):
            require(observed[1]==expected[1] and abs(observed[0]-expected[0])<0.01,
                    'UART data/boundary mismatch (requires exact 80-clock cells)')
        require(c['end']>=start+10*BIT_NS+128*PERIOD-0.01,'insufficient stop/quiet-tail observation')
    else:
        require(not edges,'timeout emitted a response or stale TX pulse')
        require(status>>24==4,'timeout did not report WAIT fault 4')
        reference=requests[-1][0] if requests else c['start']
        deadline=reference+512*PERIOD
        prior=[s for s in states if s[0]<=deadline+0.01]
        require(bool(prior),'no observation at timeout bound')
        if prior:require(prior[-1][2]==0 and bool(prior[-1][3]&8),'fault/release exceeded 512 clocks')
        require(c['end']>=deadline+1024*PERIOD-0.01,'insufficient stale-action observation')
    return errors

def read_trace(path):
    cases={}
    for line in path.read_text().splitlines():
        f=line.split(',');kind=f[0];i=int(f[1])
        if kind=='B':cases[i]={'id':i,'mode':int(f[2]),'byte':int(f[3]),'phase':int(f[4]),'start':float(f[5]),'states':[],'requests':[]}
        elif kind=='S':cases[i]['states'].append((float(f[2]),int(f[3]),int(f[4]),int(f[5])))
        elif kind=='R':cases[i]['requests'].append((float(f[2]),int(f[3])))
        elif kind=='E':cases[i]['end']=float(f[2])
        elif kind=='H':cases[i]['status']=int(f[2])
        else:raise ValueError(f'unknown trace record {kind}')
    return list(cases.values())

def self_test():
    """Synthetic checker sensitivity; not a firmware or RTL success claim."""
    import copy
    for byte in range(256):
        c={'mode':0,'byte':byte,'phase':3,'start':0,'states':[(0,254,0,0)],'requests':[],'status':0}
        t=815.5
        for bit in range(7,-1,-1):
            c['requests'].append((t,1));t+=(80 if (byte>>bit)&1 else 40)*PERIOD
            c['requests'].append((t,0));t+=40*PERIOD if bit else 0
        start=t+32*PERIOD
        c['states'] += [(when,254 if level else 252,2,2) for when,level in expected_edges(byte^0xa5,start)]
        c['end']=start+10*BIT_NS+128*PERIOD
        c['states'].append((c['end'],254,0,0))
        assert not check_case(c),(byte,check_case(c))
    shifted=copy.deepcopy(c);t,p,o,u=shifted['states'][2];shifted['states'][2]=(t+PERIOD,p,o,u)
    assert check_case(shifted),'one-clock boundary error escaped'
    missing=copy.deepcopy(c);missing['states']=[(0,254,0,0),(c['end'],254,0,0)]
    assert check_case(missing),'missing response escaped'
    wrong=copy.deepcopy(c);wrong['states']=[(0,254,0,0)]+[(t,254 if v else 252,2,2) for t,v in expected_edges((c['byte']^0xa5)^1,start)]+[(c['end'],254,0,0)]
    assert check_case(wrong),'wrong response byte escaped'
    timeout={'mode':1,'byte':90,'phase':3,'start':0,'states':[(0,254,0,0),(100,254,2,2),(400*PERIOD,254,0,8),(1536*PERIOD,254,0,8)],'requests':[],'status':4<<24,'end':1536*PERIOD}
    assert not check_case(timeout),check_case(timeout)
    late=copy.deepcopy(timeout);late['states'][2]=(513*PERIOD,254,0,8)
    assert check_case(late),'late fault/release escaped'
    stale=copy.deepcopy(timeout);stale['states'].insert(3,(600*PERIOD,252,2,8))
    assert check_case(stale),'post-timeout stale output escaped'
    print('PASS monitor self-test: 256 valid responses and timeout; wrong byte, missing response, one-clock boundary, late timeout and stale output rejected')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('program',type=Path,nargs='?');p.add_argument('--root',type=Path,default=ROOT)
    p.add_argument('--bench',type=Path,default=Path(__file__).with_name('tb_heldout.sv'))
    p.add_argument('--build-dir',type=Path,default=Path('build/heldout'))
    p.add_argument('--no-load',action='store_true',help='negative control: leave all program words invalid')
    p.add_argument('--limit',type=int,default=0,help='diagnostic only; zero runs all 777 cases')
    p.add_argument('--self-test',action='store_true');p.add_argument('--timeout',type=int,default=180)
    a=p.parse_args()
    if a.self_test:self_test();return 0
    root=a.root.resolve();bench=a.bench.resolve();out=(root/a.build_dir).resolve();out.mkdir(parents=True,exist_ok=True)
    if not a.no_load and a.program is None:p.error('program required except for --no-load')
    words=[] if a.no_load else [int(x,16) for x in a.program.read_text().split()]
    if not a.no_load and (not 1<=len(words)<=256 or any(not 0<=x<2**32 for x in words)):p.error('program must contain 1..256 unsigned hex words')
    image=out/'input.hex';image.write_text(''.join(f'{x:08x}\n' for x in words))
    env=os.environ.copy();td=root.parents[1]/'work/tools/oss-cad-suite'
    if td.is_dir():env['PATH']=os.pathsep.join([str(td/'bin'),str(td/'lib'),env.get('PATH','')])
    iv=shutil.which('iverilog',path=env['PATH']);vv=shutil.which('vvp',path=env['PATH'])
    if not iv or not vv:p.error('iverilog/vvp unavailable')
    model_dir=next((d for d in [root/'build/pdk/sram',root.parents[1]/'work/pdk/sram'] if d.is_dir()),root/'build/pdk/sram')
    models=[model_dir/'RM_IHPSG13_1P_256x32_c2_bm_bist.v',model_dir/'RM_IHPSG13_1P_core_behavioral_bm_bist.v']
    sources=[root/f for f in RTL]
    receiver = root/'src/pl_receiver.v'
    if receiver.is_file(): sources.append(receiver)
    sources += models+[bench]
    exe=out/'heldout.vvp';trace=out/'external_pins.csv'
    compile_cmd=[iv,'-g2012','-Wall','-DSIM','-DFUNCTIONAL','-DPL_USE_IHP_SRAM','-s','tb_heldout','-o',str(exe)]+list(map(str,sources))
    report={'evidence_level':'whole-chip RTL simulation with unmodified actual SRAM functional models',
            'hardware_tag':'rtl-freeze-1','sources_sha256':{str(f):digest(f) for f in sources},'runner_sha256':digest(__file__),
            'program_sha256':digest(image),'program_words':len(words),'no_load':a.no_load,'diagnostic_limit':a.limit,
            'limitations':'Digital external pins only; no analog, metastability, timing-annotated or silicon claims.'}
    report['hardware_commit']=subprocess.check_output(['git','rev-parse','rtl-freeze-1^{}'],cwd=root,text=True).strip()
    frozen={}
    for name in RTL:
        tagged=subprocess.check_output(['git','show',f'rtl-freeze-1:{name}'],cwd=root)
        current=(root/name).read_bytes().replace(b'\r\n',b'\n')
        frozen[name]=current==tagged.replace(b'\r\n',b'\n')
    report['matches_frozen_rtl']=frozen
    if not all(frozen.values()):
        report['status']='FAIL';report['reason']='RTL differs from frozen tag; postfreeze claim invalid'
        (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
        print(report['reason']);return 1
    report['tools']={name:subprocess.run([tool,'-V'],capture_output=True,text=True,env=env).stdout for name,tool in [('iverilog',iv),('vvp',vv)]}
    report['compile_command']=compile_cmd
    compile_result=subprocess.run(compile_cmd,cwd=root,env=env,capture_output=True,text=True)
    (out/'compile.log').write_text(compile_result.stdout+compile_result.stderr)
    report['compile_exit']=compile_result.returncode
    report['status']='FAIL'
    if compile_result.returncode==0:
        run_cmd=[vv,str(exe),f'+TRACE={trace}',f'+PROGRAM={image}',f'+WORDS={len(words)}',f'+NO_LOAD={int(a.no_load)}',f'+LIMIT={a.limit}']
        report['run_command']=run_cmd
        try:
            result=subprocess.run(run_cmd,cwd=root,env=env,capture_output=True,text=True,timeout=a.timeout)
            (out/'simulation.log').write_text(result.stdout+result.stderr)
            report['run_exit']=result.returncode
            if result.returncode==0 and 'RECORDER_COMPLETE' in result.stdout:
                cases=read_trace(trace)
                report['cases']=[{'id':c['id'],'mode':c['mode'],'byte':c['byte'],'phase_ns':c['phase'],'errors':check_case(c)} for c in cases]
                expected_count=a.limit or 777
                report['complete_case_count']=len(cases)==expected_count
                report['trace_sha256']=digest(trace)
                if report['complete_case_count'] and all(not c['errors'] for c in report['cases']):report['status']='PASS'
        except subprocess.TimeoutExpired:
            report['run_exit']=None;report['reason']='simulation timeout'
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report['status'],len(report.get('cases',[])),'cases;',out/'report.json')
    for c in report.get('cases',[]):
        if c['errors']:print('FAIL case',c['id'],c['errors'][:4]);break
    return 0 if report['status']=='PASS' else 1

if __name__=='__main__':raise SystemExit(main())
