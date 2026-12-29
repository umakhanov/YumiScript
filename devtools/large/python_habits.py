"""The share of Python files that use a thing (docs/FEATURES_VS_RU.md, column "Как часто"): python3 devtools/large/python_habits.py SITE_PACKAGES..."""
import ast,sys,glob,collections,os
roots=sys.argv[1:]
c=collections.Counter(); n=0; pk=set()
OPS={'__add__','__sub__','__mul__','__eq__','__lt__','__getitem__','__len__','__contains__','__iter__','__call__','__hash__','__or__','__and__'}
for r in roots:
  for d,ds,fs in os.walk(r):
    if 'test' in d or 'pip' in d.split('/') or '__pycache__' in d: continue
    for f in fs:
      if not f.endswith('.py') or f.startswith('test'): continue
      p=os.path.join(d,f)
      try: t=ast.parse(open(p,encoding='utf8').read())
      except Exception: continue
      if sum(1 for _ in open(p,encoding='utf8'))<30: continue
      n+=1; pk.add(os.path.relpath(p,r).split('/')[0]); s=set()
      for x in ast.walk(t):
        k=type(x).__name__
        if k in('ListComp','DictComp','SetComp'): s.add('comprehension')
        if k=='GeneratorExp': s.add('generator expression')
        if k in('Yield','YieldFrom'): s.add('yield')
        if k in('With','AsyncWith'): s.add('with')
        if k in('AsyncFunctionDef','Await'): s.add('async/await')
        if k=='Lambda': s.add('function literal')
        if k=='Match': s.add('match')
        if k=='Assert': s.add('assert')
        if k=='Starred' or (k=='arguments' and (x.vararg or x.kwarg)): s.add('*args/**kwargs')
        if k=='ExceptHandler' and x.type is not None: s.add('except by kind')
        if k=='BinOp' and type(x.op).__name__ in('BitAnd','BitXor','LShift','RShift'): s.add('bit operations')
        if k=='Call' and isinstance(x.func,ast.Name):
          if x.func.id in('isinstance','issubclass'): s.add('isinstance')
          if x.func.id=='super': s.add('super')
          if x.func.id in('getattr','hasattr','setattr','vars'): s.add('reflection')
          if x.func.id=='zip': s.add('zip')
        if k in('FunctionDef','AsyncFunctionDef'):
          for z in x.decorator_list:
            m=ast.unparse(z)
            if m.startswith('property') or m.endswith('.setter'): s.add('property')
            elif m in('staticmethod','classmethod'): s.add('static/class method')
            else: s.add('other decorator')
          if x.name in OPS: s.add('operator methods')
          if x.returns or any(a.annotation for a in x.args.args): s.add('type hints')
        if k=='ClassDef':
          s.add('class'); b=' '.join(ast.unparse(z) for z in x.bases)
          if x.bases and b not in('object','ABC'): s.add('inheritance')
          if 'Enum' in b: s.add('enum')
          if 'ABC' in b or 'Protocol' in b: s.add('abstract/protocol')
          if 'Generic' in b: s.add('own generic')
          if any('dataclass' in ast.unparse(z) for z in x.decorator_list): s.add('dataclass')
        if k=='Name' and x.id=='TypeVar': s.add('own generic')
        if k=='JoinedStr': s.add('f-string')
        if k in('Import','ImportFrom'):
          m=[a.name for a in x.names] if k=='Import' else [x.module or '']
          for q in m:
            q=q.split('.')[0]
            if q in('threading','concurrent','multiprocessing'): s.add('threads/processes')
            if q in('ctypes','cffi'): s.add('C libraries')
            if q=='numpy': s.add('numpy')
      c.update(s)
print(n,'files',len(pk),'packages')
for k,v in c.most_common(): print(f'{v/n*100:5.1f} % {k}')
