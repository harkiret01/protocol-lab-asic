#!/usr/bin/env python3
"""Plot recorded external pins; never synthesize an illustrative waveform."""
from pathlib import Path
import csv
import hashlib
import json
import os

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('MPLCONFIGDIR', str(ROOT/'build/plot-cache'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

TRACE = ROOT/'evidence/functional/heldout-complete/external_pins.csv'
PERIOD = 25.0

def read_cases():
    cases = {}
    with TRACE.open(encoding='utf-8', newline='') as stream:
        for row in csv.reader(stream):
            kind, identifier = row[0], int(row[1])
            if kind == 'B':
                cases[identifier] = dict(id=identifier, mode=int(row[2]), byte=int(row[3]),
                                         phase=int(row[4]), start=float(row[5]), states=[], requests=[])
            elif kind == 'S':
                cases[identifier]['states'].append(tuple([float(row[2]), *map(int, row[3:])]))
            elif kind == 'R':
                cases[identifier]['requests'].append((float(row[2]), int(row[3])))
            elif kind == 'E':
                cases[identifier]['end'] = float(row[2])
            elif kind == 'H':
                cases[identifier]['status'] = int(row[2])
    return list(cases.values())

def style(axis, label):
    axis.set_yticks([0, 1], ['low', 'high'])
    axis.set_ylim(-.25, 1.4)
    axis.set_ylabel(label, rotation=0, ha='right', va='center', labelpad=17)
    axis.spines[['top', 'right', 'left']].set_visible(False)
    axis.grid(axis='x', color='#e2e8f0', linewidth=.7)
    axis.tick_params(axis='y', length=0)

def save(fig, directory, name):
    svg = directory/f'{name}.svg'
    fig.savefig(svg, metadata={'Date': None}, bbox_inches='tight')
    svg.write_text('\n'.join(line.rstrip() for line in svg.read_text(encoding='utf-8').splitlines())+'\n',
                   encoding='utf-8', newline='\n')
    fig.savefig(directory/f'{name}.png', dpi=180, bbox_inches='tight')
    plt.close(fig)

def main():
    plt.rcParams.update({'font.family':'DejaVu Sans', 'font.size':10,
                         'svg.fonttype':'none', 'svg.hashsalt':'protocol-lab-evidence', 'axes.titleweight':'bold'})
    cases=read_cases()
    normal=next(c for c in cases if c['mode']==0 and c['byte']==0x3c and c['phase']==11)
    fault=next(c for c in cases if c['mode']==3 and c['phase']==11)
    directory=ROOT/'docs/figures';directory.mkdir(parents=True, exist_ok=True)
    reference=normal['requests'][0][0]
    times=[(s[0]-reference)/PERIOD for s in normal['states']]
    uart_start=next(s[0] for s in normal['states'] if not (s[1]&2))
    last_fall=normal['requests'][-1][0]
    latency=(uart_start-last_fall)/PERIOD
    fig, axes=plt.subplots(2, 1, figsize=(12, 5), sharex=True)
    fig.subplots_adjust(hspace=.55, top=.76, bottom=.18, left=.14)
    fig.suptitle('One frozen circuit, a new 20-instruction protocol', x=.14, ha='left', fontsize=17)
    fig.text(.14, .83, 'Recorded digital simulation: request 0x3C → response 0x99   |   external launch phase 11 ns', color='#475569')
    for axis, bit, label, color in [(axes[0],0,'Request\npin 0','#2563eb'),(axes[1],1,'Response\npin 1','#0f766e')]:
        axis.step(times, [(s[1]>>bit)&1 for s in normal['states']], where='post', color=color, linewidth=1.8)
        style(axis,label)
    for bit, (rise, fall) in enumerate(zip(normal['requests'][::2],normal['requests'][1::2])):
        axes[0].text(((rise[0]+fall[0])/2-reference)/PERIOD,1.14,str((0x3c>>(7-bit))&1),ha='center',color='#1e40af')
    lower=(last_fall-reference)/PERIOD+20;upper=(last_fall-reference)/PERIOD+128
    axes[1].axvspan(lower,upper,color='#d1fae5',zorder=-1)
    axes[1].annotate(f'Start after {latency:.2f} cycles\nallowed: 20–128',
                     xy=((uart_start-reference)/PERIOD,.05), xytext=(lower+150,1.25),
                     arrowprops={'arrowstyle':'->','color':'#64748b'}, fontsize=9, color='#334155')
    axes[1].set_xlim(-20,(uart_start-reference)/PERIOD+840)
    axes[1].set_xlabel('Core cycles after the first request edge (25 ns per cycle at the 40 MHz target)')
    fig.text(.14,.035,'Measured external pins from case %d. UART cells are 80 cycles. Real SRAM functional model; no silicon or analog claim.'%normal['id'],fontsize=8,color='#64748b')
    save(fig,directory,'heldout_response')

    reference=fault['requests'][0][0]
    times=[(s[0]-reference)/PERIOD for s in fault['states']]
    fault_time=next(s[0] for s in fault['states'] if s[0]>=reference and s[3]&8)
    assert all(s[2]==0 for s in fault['states'] if s[0]>=reference)
    delay=(fault_time-reference)/PERIOD
    fig,axes=plt.subplots(2,1,figsize=(12,4.8),sharex=True)
    fig.subplots_adjust(hspace=.5,top=.75,bottom=.18,left=.14)
    fig.suptitle('A stuck request becomes a bounded, visible fault',x=.14,ha='left',fontsize=17)
    fig.text(.14,.82,'Recorded digital simulation: input remains high; fault 4 is reported and TX stays released.',color='#475569')
    for axis,values,label,color in [(axes[0],[s[1]&1 for s in fault['states']],'Request\npin 0','#2563eb'),
                                    (axes[1],[(s[3]>>3)&1 for s in fault['states']],'Fault\nindicator','#b45309')]:
        axis.step(times,values,where='post',color=color,linewidth=1.8);style(axis,label)
        axis.axvline(512,color='#9f1239',linestyle='--',linewidth=1)
    axes[1].text(530,.25,'512-cycle bound',color='#9f1239',fontsize=9)
    axes[1].annotate(f'Fresh fault after {delay:.2f} cycles',xy=(delay,1),xytext=(650,1.2),
                     arrowprops={'arrowstyle':'->','color':'#64748b'},fontsize=9,color='#334155')
    axes[1].set_xlim(-10,1560)
    axes[1].set_xlabel('Core cycles after the stuck-high request edge')
    fig.text(.14,.035,'Case %d. No response or stale output during the additional 1,024-cycle observation. Real SRAM functional model.'%fault['id'],fontsize=8,color='#64748b')
    save(fig,directory,'heldout_timeout')
    manifest={'source_trace':TRACE.relative_to(ROOT).as_posix(),
              'trace_sha256':hashlib.sha256(TRACE.read_bytes()).hexdigest(),
              'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'matplotlib':matplotlib.__version__, 'cases':[normal['id'],fault['id']],
              'response_delay_cycles':latency,'fault_delay_cycles':delay,
              'scope':'Plots of recorded digital external pins, not fabricated silicon or analog measurements.'}
    (directory/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(manifest,indent=2))

if __name__=='__main__':main()
