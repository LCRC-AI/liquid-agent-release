"""Versioned presentation defaults; no scientific processing or import-time rc changes.

The lock serializes our render contexts within a process. It does not make third
party pyplot calls thread-safe; existing analysis worker isolation still applies.
"""
from contextlib import contextmanager
from functools import wraps
import hashlib
import re
from threading import RLock
import textwrap

STYLE_VERSION = 'liquid-scientific-2'
FONT_REFERENCE_SIZE = 12
PRIMARY = '#0072B2'
SECONDARY = '#009E73'
MISSING_COLOR = '#E4E7EB'
SEQUENTIAL_CMAP = 'cividis'
DIVERGING_CMAP = 'BrBG'
PALETTE = ('#0072B2', '#D55E00', '#009E73', '#CC79A7', '#6B5CA5', '#A6761D', '#4D4D4D', '#268BB2')
_MARKERS = ('o','s','^','D','v','P','X','<','>','h')
_LINES = ('-','--','-.',':')
_RENDER_LOCK = RLock()


def wrap_label(text, width=28):
    return '\n'.join(textwrap.fill(line, width=width, break_long_words=True, break_on_hyphens=False)
                     for line in str(text).split('\n'))


def group_styles(labels):
    """Stable category semantics across subsets; marker/line are redundant cues."""
    result={}
    for label in dict.fromkeys(str(x) for x in labels):
        token=label.casefold().strip(); number=int.from_bytes(hashlib.sha256(token.encode()).digest()[:8],'big')
        ordinal=re.fullmatch(r'(?:run\s*)?(\d+)',token)
        if ordinal:number=int(ordinal.group(1))
        color=PALETTE[number % len(PALETTE)]
        if token in {'control','healthy','normal','nc','negative'}:color=PRIMARY
        elif token in {'case','tumor','tumour','cancer','positive'}:color=PALETTE[1]
        marker_index = number if ordinal else number // 8
        line_index = number + number // 8 if ordinal else number // 80
        result[label]={'color':color,'marker':_MARKERS[marker_index%len(_MARKERS)],'linestyle':_LINES[line_index%4]}
    return result


@contextmanager
def plot_context():
    import matplotlib as mpl
    from cycler import cycler
    settings={'font.family':'DejaVu Sans','font.size':FONT_REFERENCE_SIZE,'axes.titlesize':15,'axes.titleweight':'semibold',
        'axes.titlepad':15,'axes.labelsize':12,'axes.labelpad':9,'xtick.labelsize':11,'ytick.labelsize':11,
        'legend.fontsize':11,'legend.title_fontsize':11,'figure.titlesize':16,'figure.labelsize':12,
        'legend.frameon':False,'figure.facecolor':'white',
        'axes.facecolor':'white','savefig.facecolor':'white','text.color':'#25323B','axes.labelcolor':'#25323B',
        'xtick.color':'#4B5963','ytick.color':'#4B5963','axes.edgecolor':'#9EA9B1','axes.linewidth':.65,
        'axes.spines.top':False,'axes.spines.right':False,'axes.grid':False,'grid.color':'#DDE3E8',
        'grid.linewidth':.5,'grid.alpha':.65,'lines.linewidth':1.65,'lines.markersize':4.5,
        'patch.linewidth':.65,'xtick.major.width':.6,'ytick.major.width':.6,'xtick.major.size':3,
        'ytick.major.size':3,'axes.prop_cycle':cycler(color=PALETTE),'image.cmap':SEQUENTIAL_CMAP,
        'pdf.fonttype':42,'ps.fonttype':42,'svg.fonttype':'none','savefig.bbox':None}
    with _RENDER_LOCK, mpl.rc_context(settings):yield


def scientific_plot(function):
    @wraps(function)
    def wrapped(*args,**kwargs):
        with plot_context():return function(*args,**kwargs)
    return wrapped


def style_axes(ax, *, grid=None):
    ax.set_facecolor('white')
    ax.spines['top'].set_visible(False);ax.spines['right'].set_visible(False)
    if grid:ax.grid(True,axis=grid,color='#DDE3E8',linewidth=.5,alpha=.65);ax.set_axisbelow(True)
    return ax


def apply_plotly_style(fig):
    fig.update_layout(template='plotly_white',font={'family':'Arial, sans-serif','size':16,'color':'#25323B'},
        title={'font':{'size':22}},hoverlabel={'font':{'size':16}},
        paper_bgcolor='white',plot_bgcolor='white',colorway=list(PALETTE),
        margin={'l':80,'r':50,'t':85,'b':80},legend={'bgcolor':'rgba(255,255,255,0)','font':{'size':15},'title':{'font':{'size':16}}})
    axis={'showline':True,'linecolor':'#9EA9B1','gridcolor':'#E5EAEE','zeroline':False,
          'tickfont':{'size':15},'title':{'font':{'size':17},'standoff':14},'automargin':True}
    fig.update_xaxes(**axis);fig.update_yaxes(**axis)
    scene_axis={'tickfont':{'size':15},'title':{'font':{'size':17}}}
    fig.update_scenes(xaxis=scene_axis,yaxis=scene_axis,zaxis=scene_axis)
    fig.update_annotations(font={'size':16})
    colorbar={'tickfont':{'size':15},'title':{'font':{'size':17}}}
    coloraxes=set()
    for trace in fig.data:
        if hasattr(trace,'textfont'):trace.textfont.update(size=16)
        coloraxis=getattr(trace,'coloraxis',None)
        if coloraxis:coloraxes.add(coloraxis)
        if hasattr(trace,'colorbar') and not coloraxis and getattr(trace,'showscale',None) is not False:
            trace.colorbar.update(colorbar)
        marker=getattr(trace,'marker',None)
        if marker is not None and getattr(marker,'coloraxis',None):coloraxes.add(marker.coloraxis)
        if marker is not None and hasattr(marker,'colorbar') and marker.showscale is True and not marker.coloraxis:
            trace.marker.colorbar.update(colorbar)
    for name in coloraxes:
        axis=fig.layout[name]
        if axis.showscale is not False:axis.colorbar.update(colorbar)
    return fig
