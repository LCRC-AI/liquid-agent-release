"""Bounded inert reader for the reviewed Fragle resources.

No pickle/joblib/torch deserializer, imported GLOBAL, callable REDUCE or
serialized estimator constructor is used. The original CC-BY-NC-SA resource
rights remain separate; reading them does not authorize redistribution.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import io
import math
from pathlib import Path
import pickletools
import re
from typing import Any
import zipfile

import numpy as np


@dataclass(frozen=True)
class Symbol:
    name: str


@dataclass
class Descriptor:
    kind: str
    arguments: tuple = ()
    state: Any = field(default_factory=dict)


@dataclass(frozen=True)
class Storage:
    key: str
    dtype: str
    count: int


@dataclass(frozen=True)
class Tensor:
    storage: Storage
    shape: tuple[int, ...]


_GLOBALS = {
    'collections OrderedDict': 'ordered',
    'torch._utils _rebuild_tensor_v2': 'tensor',
    'torch FloatStorage': 'f4', 'torch LongStorage': 'i8',
    'numpy.core.multiarray _reconstruct': 'array',
    'numpy._core.multiarray _reconstruct': 'array',
    'numpy.core.multiarray scalar': 'scalar',
    'numpy._core.multiarray scalar': 'scalar',
    'numpy ndarray': 'ndarray', 'numpy dtype': 'dtype',
    'joblib.numpy_pickle NumpyArrayWrapper': 'joblib_array',
    'sklearn.svm._classes SVC': 'svc',
}


def _numeric_dtype(descriptor: Descriptor) -> np.dtype:
    if not isinstance(descriptor, Descriptor) or descriptor.kind != 'dtype':
        raise ValueError('Numeric dtype descriptor required.')
    args = descriptor.arguments
    if len(args)!=3 or args[1:]!=(False,True) or args[0] not in {'f4', 'f8', 'i4', 'i8', 'u4', 'u8', 'b1'}:
        raise ValueError('Only reviewed primitive numeric dtypes are permitted.')
    state = descriptor.state
    if state and (not isinstance(state, tuple) or len(state) != 8 or state[0] != 3
                  or state[1] not in {'<', '=', '|'} or any(x is not None for x in state[2:5])
                  or state[5:] != (-1, -1, 0)):
        raise ValueError('Structured, object, nonnative or unreviewed dtype state rejected.')
    return np.dtype(args[0])


def _array(shape, dtype, payload, order='C') -> np.ndarray:
    if (not isinstance(shape, tuple) or len(shape) > 4
            or any(type(x) is not int or not 0 <= x <= 2_000_000 for x in shape)
            or math.prod(shape) > 2_000_000 or order not in {'C', 'F'}):
        raise ValueError('Array shape/order exceeds reviewed bounds.')
    dt = _numeric_dtype(dtype)
    if not isinstance(payload, bytes) or len(payload) != math.prod(shape) * dt.itemsize:
        raise ValueError('Numeric payload extent differs from array descriptor.')
    return np.frombuffer(payload, dt).copy().reshape(shape, order=order)


def read_inert(payload: bytes, *, allow_joblib: bool = False) -> Any:
    """Interpret protocol 2/4 descriptor opcodes without invoking them."""
    if not isinstance(payload, bytes) or not 1 <= len(payload) <= 2_000_000:
        raise ValueError('Inert descriptor size must be between one byte and 2 MB.')
    stream = io.BytesIO(payload)
    stack, memo = [], {}
    marker = object()
    stopped = False
    def mark():
        positions = [i for i, value in enumerate(stack) if value is marker]
        if not positions:raise ValueError('Missing inert stack mark.')
        i = positions[-1]; values = stack[i + 1:]; del stack[i:]
        return values
    def set_items(target, values):
        if not isinstance(target, dict) or len(values) % 2:raise ValueError('Invalid dictionary opcode.')
        for key, value in zip(values[::2], values[1::2]):
            if not isinstance(key, (str, int)):raise ValueError('Unreviewed dictionary key.')
            if key in target:raise ValueError('Duplicate inert descriptor key.')
            target[key] = value
    try:
        for operations, (op, arg, pos) in enumerate(pickletools.genops(stream), 1):
            if operations > 100_000 or len(stack) > 10_000 or len(memo) > 10_000:
                raise ValueError('Inert descriptor complexity budget exceeded.')
            name = op.name
            if name == 'PROTO':
                if pos != 0 or arg not in {2, 4}:raise ValueError('Only reviewed protocol 2/4 permitted.')
            elif name == 'FRAME':
                if arg > len(payload) - stream.tell():raise ValueError('Invalid frame extent.')
            elif name == 'MARK':stack.append(marker)
            elif name in {'EMPTY_DICT','EMPTY_LIST','EMPTY_TUPLE'}:stack.append({'EMPTY_DICT':dict,'EMPTY_LIST':list,'EMPTY_TUPLE':tuple}[name]())
            elif name in {'BINUNICODE','SHORT_BINUNICODE','BINBYTES','SHORT_BINBYTES','BININT','BININT1','BININT2','BINFLOAT','LONG1'}:
                if isinstance(arg, str) and len(arg) > 4096:raise ValueError('Descriptor string exceeds budget.')
                stack.append(arg)
            elif name == 'NONE':stack.append(None)
            elif name in {'NEWTRUE','NEWFALSE'}:stack.append(name == 'NEWTRUE')
            elif name in {'BINPUT','LONG_BINPUT','MEMOIZE'}:
                index = len(memo) if name == 'MEMOIZE' else arg
                if not stack or index in memo or not 0 <= index < 10000:raise ValueError('Invalid memo assignment.')
                memo[index] = stack[-1]
            elif name in {'BINGET','LONG_BINGET'}:stack.append(memo[arg])
            elif name == 'GLOBAL' or name == 'STACK_GLOBAL':
                if name == 'STACK_GLOBAL':
                    member, module = stack.pop(), stack.pop(); arg = f'{module} {member}'
                if arg not in _GLOBALS or (_GLOBALS[arg] in {'joblib_array','svc'} and not allow_joblib):
                    raise ValueError('Unreviewed executable global rejected.')
                stack.append(Symbol(_GLOBALS[arg]))
            elif name == 'TUPLE':stack.append(tuple(mark()))
            elif name in {'TUPLE1','TUPLE2','TUPLE3'}:
                count = int(name[-1]); values = stack[-count:]; del stack[-count:]; stack.append(tuple(values))
            elif name == 'APPEND':
                value=stack.pop()
                if not isinstance(stack[-1],list):raise ValueError('Invalid list opcode.')
                stack[-1].append(value)
            elif name == 'APPENDS':
                values=mark()
                if not isinstance(stack[-1],list):raise ValueError('Invalid list opcode.')
                stack[-1].extend(values)
            elif name == 'SETITEM':
                value,key=stack.pop(),stack.pop();set_items(stack[-1],[key,value])
            elif name == 'SETITEMS':values=mark();set_items(stack[-1],values)
            elif name == 'BINPERSID':
                value=stack.pop()
                if (not isinstance(value,tuple) or len(value)!=5 or value[0]!='storage'
                    or value[1] not in {Symbol('f4'),Symbol('i8')} or not isinstance(value[2],str)
                    or not re.fullmatch(r'[0-9]{1,4}',value[2]) or not isinstance(value[3],str)
                    or not re.fullmatch(r'cpu|cuda:[0-9]+',value[3]) or type(value[4]) is not int
                    or not 1<=value[4]<=2_000_000):raise ValueError('Invalid tensor storage descriptor.')
                stack.append(Storage(value[2],value[1].name,value[4]))
            elif name == 'NEWOBJ':
                args,cls=stack.pop(),stack.pop()
                if not allow_joblib or cls not in {Symbol('joblib_array'),Symbol('svc')} or args != ():
                    raise ValueError('Executable object construction rejected.')
                stack.append(Descriptor(cls.name))
            elif name == 'REDUCE':
                args,function=stack.pop(),stack.pop()
                if not isinstance(args,tuple):raise ValueError('Invalid inert reduction arguments.')
                if function == Symbol('ordered') and args == ():stack.append({})
                elif function == Symbol('dtype'):
                    descriptor=Descriptor('dtype',args);_numeric_dtype(descriptor);stack.append(descriptor)
                elif function == Symbol('array') and args == (Symbol('ndarray'),(0,),b'b'):
                    stack.append(Descriptor('array'))
                elif function == Symbol('scalar') and len(args)==2:
                    stack.append(_array((),args[0],args[1]).item())
                elif function == Symbol('tensor') and len(args)==6:
                    storage,offset,shape,stride,grad,hooks=args
                    if (not isinstance(storage,Storage) or offset!=0 or grad is not False or hooks!={}
                        or not isinstance(shape,tuple) or len(shape)>4 or any(type(n)is not int or n<1 for n in shape)):
                        raise ValueError('Only contiguous unhooked tensors permitted.')
                    expected=[];total=1
                    for n in reversed(shape):expected.insert(0,total);total*=n
                    if tuple(expected)!=stride or total!=storage.count:raise ValueError('Tensor extent/stride mismatch.')
                    stack.append(Tensor(storage,shape))
                else:raise ValueError('Callable or unreviewed reduction rejected.')
            elif name == 'BUILD':
                state=stack.pop(); target=stack[-1]
                if isinstance(target,dict):
                    if not isinstance(state,dict) or set(state)!={'_metadata'}:raise ValueError('Unreviewed tensor metadata state.')
                elif isinstance(target,Descriptor) and target.kind=='dtype':
                    target.state=state;_numeric_dtype(target)
                elif isinstance(target,Descriptor) and target.kind=='array':
                    if not isinstance(state,tuple) or len(state)!=5 or state[0]!=1 or type(state[3])is not bool:
                        raise ValueError('Unreviewed array construction state.')
                    stack[-1]=_array(state[1],state[2],state[4],'F' if state[3] else 'C')
                    for index,value in list(memo.items()):
                        if value is target:memo[index]=stack[-1]
                elif isinstance(target,Descriptor) and target.kind=='svc' and allow_joblib:
                    if not isinstance(state,dict):raise ValueError('Selector state must be inert dictionary.')
                    target.state=state
                elif isinstance(target,Descriptor) and target.kind=='joblib_array' and allow_joblib:
                    if (not isinstance(state,dict) or set(state)-{'subclass','shape','order','dtype','allow_mmap','numpy_array_alignment_bytes'}
                        or state.get('subclass')!=Symbol('ndarray')):raise ValueError('Unreviewed joblib array wrapper.')
                    shape=state['shape'];dt=_numeric_dtype(state['dtype']);count=math.prod(shape)
                    if count>2_000_000:raise ValueError('Joblib array extent exceeds bound.')
                    alignment=state.get('numpy_array_alignment_bytes')
                    if alignment is not None:
                        if alignment!=16:raise ValueError('Unreviewed joblib alignment.')
                        padding=stream.read(1)
                        if len(padding)!=1 or padding[0]>16:raise ValueError('Invalid array padding.')
                        if stream.read(padding[0]) != b'\xff'*padding[0]:raise ValueError('Invalid array padding bytes.')
                    stack[-1]=_array(shape,state['dtype'],stream.read(count*dt.itemsize),state['order'])
                    # Memo aliases point to the materialized array, not its inert wrapper.
                    for index,value in list(memo.items()):
                        if value is target:memo[index]=stack[-1]
                else:raise ValueError('Executable or unreviewed BUILD rejected.')
            elif name == 'STOP':
                if len(stack)!=1 or stream.tell()!=len(payload):raise ValueError('Trailing data or invalid final stack.')
                stopped=True;break
            else:raise ValueError(f'Unsupported inert opcode: {name}.')
    except (IndexError,KeyError,TypeError,OverflowError) as error:
        raise ValueError('Invalid inert descriptor structure.') from error
    if not stopped:raise ValueError('Incomplete inert descriptor.')
    return stack[0]


def read_original_state(path: str | Path) -> dict[str,np.ndarray]:
    """Read reviewed PyTorch ZIP raw numeric storage without torch.load."""
    path=Path(path)
    if not path.is_file() or path.stat().st_size>8_000_000 or not zipfile.is_zipfile(path):
        raise ValueError('Original state must be a bounded Torch ZIP.')
    with zipfile.ZipFile(path) as archive:
        infos=archive.infolist();names=[i.filename for i in infos]
        if len(set(names))!=len(names) or len(names)>150 or sum(i.file_size for i in infos)>8_000_000:
            raise ValueError('Archive member/expansion bound exceeded.')
        if any(i.flag_bits&1 or i.compress_type!=zipfile.ZIP_STORED or '..' in Path(i.filename).parts or i.filename.startswith('/') for i in infos):
            raise ValueError('Unreviewed archive layout rejected.')
        descriptors=[name for name in names if name.endswith('/data.pkl')]
        if len(descriptors)!=1:raise ValueError('One tensor descriptor required.')
        prefix=descriptors[0][:-len('data.pkl')]
        if archive.read(prefix+'byteorder')!=b'little':raise ValueError('Only original little-endian storage permitted.')
        state=read_inert(archive.read(descriptors[0]))
        if not isinstance(state,dict) or len(state)>130:raise ValueError('Invalid numeric state dictionary.')
        output={}
        for key,value in state.items():
            if not isinstance(key,str) or not isinstance(value,Tensor):raise ValueError('Only numeric tensors permitted in state.')
            raw=archive.read(prefix+'data/'+value.storage.key)
            if len(raw)!=value.storage.count*np.dtype(value.storage.dtype).itemsize:raise ValueError('Storage extent mismatch.')
            array=np.frombuffer(raw,np.dtype(value.storage.dtype)).copy().reshape(value.shape)
            if not np.isfinite(array).all():raise ValueError('Nonfinite model tensor rejected.')
            output[key]=array
        return output
