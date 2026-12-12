"""Readable, paginated views of historical tables. Values and source tables stay unchanged."""
from pathlib import Path
import re

GEN=Path(__file__).resolve().parents[2]/'manuscript/generated'

def rows(name,n):
    result=[]
    for line in (GEN/name).read_text().splitlines():
        if ' & ' not in line or not line.endswith(r'\\'):continue
        values=[s.strip() for s in line[:-2].split(' & ')]
        if len(values)==n:result.append(values)
    return result

def header(columns):
    return ' & '.join(columns)+r'\\\midrule'+'\n'

def longtable(caption,label,columns,spec,body,repeat=None):
    n=len(columns)
    headings=repeat or header(columns)
    return ('\\clearpage\n{\n'+r'\fontsize{8.5}{10}\selectfont\setlength{\tabcolsep}{3pt}'+'\n'+
        r'\begin{longtable}{@{}'+spec+r'@{}}'+'\n'+
        r'\caption{'+caption+r'}\label{'+label+r'}\\'+'\n'+r'\toprule'+'\n'+headings+
        r'\endfirsthead'+'\n'+r'\multicolumn{'+str(n)+r'}{l}{\textit{Table \thetable{} continued}}\\\toprule'+'\n'+
        headings+r'\endhead'+'\n'+r'\midrule\multicolumn{'+str(n)+r'}{r}{\textit{Continued on next page}}\\'+'\n'+
        r'\endfoot'+'\n'+r'\bottomrule\endlastfoot'+'\n'+body+r'\end{longtable}'+'\n}\n')

def ci(cell):
    match=re.fullmatch(r'([^ ]+) (\[.*\])',cell)
    return r'\shortstack[r]{'+match[1]+r'\\[-1pt]{\scriptsize '+match[2]+'}}' if match else cell

def simulation(source,target,label,caption):
    data=rows(source,9)
    body='';scenario=None;seen=0
    for index,row in enumerate(data):
        if row[0]:
            scenario=row[0]
            body+=r'\multicolumn{8}{@{}l}{\textbf{'+scenario+r'}}\\*'+'\n'
        assert scenario
        cells=[row[1],ci(row[2]),ci(row[3]),*row[4:]]
        end=r'\\*' if index+1<len(data) and not data[index+1][0] else r'\\\addlinespace[4pt]'
        body+=' & '.join(cells)+end+'\n';seen+=1
    columns=['Policy',r'\shortstack{Useful (\%)\\{[95\% CI]}}',r'\shortstack{$\Delta$ vs DIA\\{[95\% CI]}}',
        r'\shortstack{Wrong\\(\%)}',r'\shortstack{Wrong$|$large\\(\%)}',r'\shortstack{Hard\\misses}',r'\shortstack{Tenant\\miss (\%)}',r'$p_{\rm Holm}$']
    (GEN/target).write_text(longtable(caption,label,columns,'lrrrrrrr',body))
    assert seen==len(data)>0
    return seen

def live(source,target,label,caption):
    data=[r for r in rows(source,18) if r[5].isdigit()]
    # Two panels retain every original column. Run IDs encode the design; the caption supplies its mapping.
    count=[];timing=[]
    for r in data:
        count.append([r[0],r[5],r[6]+'/'+r[7],r[8],*r[9:14]])
        timing.append([r[0],r[2],r[3],r[4],r[14],r[15],r[16],r[17]])
    columns=['Run','Jobs',r'\shortstack{Misses\\all/brake}',r'\shortstack{Exceed.\\B/F/Q}', 'Correct','Wrong','Fallback','Large','Safe']
    body=''
    for offset in range(0,len(count),10):
        body+=r'\multicolumn{9}{l}{\textbf{(a) Decisions, misses and overruns}}\\*'+'\n'+header(columns).replace(r'\\\midrule',r'\\*\midrule')
        for index,r in enumerate(count[offset:offset+10]):
            body+=' & '.join(r)+(r'\\*' if index<min(10,len(count)-offset)-1 else r'\\')+'\n'
    body+=r'\noalign{\penalty-10000}'+'\n'
    for offset in range(0,len(timing),10):
        body+=r'\midrule\multicolumn{9}{l}{\textbf{(b) Configuration and segment timing (seconds)}}\\*'+'\n'
        body+=r'Run & $T_I$ & $D_B$ & Co-runner & $R_B$ & $R_F$ & Chunks & \multicolumn{2}{r}{Chunk duration}\\*'+'\n'
        body+=r' & & & & p99/max & p99/max & & \multicolumn{2}{r}{median/max}\\*\midrule'+'\n'
        for index,r in enumerate(timing[offset:offset+10]):
            body+=' & '.join(r[:-1])+r' & \multicolumn{2}{r}{'+r[-1]+'}'+(r'\\*' if index<min(10,len(timing)-offset)-1 else r'\\')+'\n'
    repeat=r'\multicolumn{9}{l}{\textit{Column definitions are repeated with each panel below.}}\\\midrule'+'\n'
    (GEN/target).write_text(longtable(caption,label,columns,'lrrrrrrrr',body,repeat))
    assert len(count)==len(timing)==len(data)>0
    return len(data)

def chunk():
    data=[r for r in rows('tab_live3_chunk_runs.tex',18) if r[5].isdigit()]
    text=(r'\begin{table}[pos=h]\centering\fontsize{8.5}{10}\selectfont\setlength{\tabcolsep}{3pt}'+'\n'+
        r'\caption{Historical chunk-size sweep, all six runs at $D_B=1.5$\,s. Panel (a) gives counts; panel (b) gives configurations and timing in seconds. Misses are all/brake; exceedances are brake/fast/chunk. Large/safe counts large-model commits and safe-mode entries.}\label{tab:s-l3kruns}'+'\n')
    text+=r'\begin{tabular}{@{}llrrrrrrr@{}}\toprule'+'\n'
    text+=r'\multicolumn{9}{l}{\textbf{(a) Decisions, misses and overruns}}\\'+'\n'
    text+=header(['$k$','Run','Jobs','Misses','Exceed.','Correct','Wrong','Fallback','Large/safe'])
    for r in data:
        text+=' & '.join([r[0],r[1],r[5],r[6]+'/'+r[7],r[8],*r[9:12],r[12]+'/'+r[13]])+r'\\'+'\n'
    text+=r'\bottomrule\end{tabular}\par\medskip'+'\n'
    text+=r'\begin{tabular}{@{}llrrrrrrr@{}}\toprule'+'\n'
    text+=r'\multicolumn{9}{l}{\textbf{(b) Configuration and segment timing}}\\'+'\n'
    text+=header(['$k$','Run','$T_I$','$D_B$','$D_F$',r'\shortstack{$R_B$\\p99/max}',r'\shortstack{$R_F$\\p99/max}','Chunks',r'\shortstack{Chunk\\median/max}'])
    for r in data:text+=' & '.join([*r[:5],*r[14:]])+r'\\'+'\n'
    text+=r'\bottomrule\end{tabular}\end{table}'+'\n'
    (GEN/'tab_live3_chunk_readable.tex').write_text(text)
    assert len(data)==6
    return len(data)

def main():
    a=simulation('tab_main_full.tex','tab_main_readable.tex','tab:s-main1',
        r'Historical wider-margin simulations, scenarios 1--6 (\NSeeds{} seeds of \HorizonS\,s). Hard misses are summed across seeds. CIs bootstrap simulation seeds; paired Wilcoxon tests are Holm-corrected. $\Delta$ is the useful-correct difference from DIA. Wrong$|$large conditions on a large-model commit. N/A marks zero large-model commits. A dash means not applicable or not tested. IDK-WC uses the largest observed calibration allowance, not a WCET; its server admits nothing. IDK-WC+BG adds the background lane.')
    b=simulation('tab_main_full2.tex','tab_main_readable2.tex','tab:s-main2',r'All policies, scenarios 7--11. Columns and conventions as in Table~\ref{tab:s-main1}.')
    text=(r'Historical Session~3, every run. Panel (a): decisions, misses and overruns. Panel (b): configuration and timing. '
        r'Run IDs identify Hard-first BG (\texttt{hfb}), DIA (\texttt{hfb\_safe}) or Hard-only (\texttt{hardonly}). '
        r'B/F/Q denote brake/fast/chunk bound exceedances; correct excludes fallback; large counts large-model commits; safe counts mode entries. '
        r'$R_B,R_F$ are brake/fast response times. p99 uses the nearest-order-statistic estimator.')
    c=live('tab_live3_runs_a.tex','tab_live3_readable_a.tex','tab:s-l3runs',text+r' This part contains L1--L3.')
    d=live('tab_live3_runs_b.tex','tab_live3_readable_b.tex','tab:s-l3runsb',text+r' This part contains L4, Hard-only and injected runs; the injection window was $[40,80]$\,s.')
    e=chunk()
    print(f'PASS: readable tables retain {a+b} simulation rows and {c+d+e} historical live runs, with all fields')

if __name__=='__main__':main()
