"""Auditable structure/pass features. None of these are LLVM source coverage."""
import collections
import hashlib
import json
import re

FEATURE_VERSION = 3
PASS = re.compile(r'^Running pass: (.+?) on ', re.M)
CHANGED = re.compile(r'^\*\*\* IR Dump After (.+?) on (.+?) \*\*\*', re.M)
CONTROL = {'ForStmt','WhileStmt','DoStmt','IfStmt','SwitchStmt','ConditionalOperator','GotoStmt'}
DECLS = {'FunctionDecl','VarDecl','ParmVarDecl','RecordDecl','TypedefDecl','FieldDecl','EnumDecl','EnumConstantDecl'}

def sha(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def children(n):
    return n.get('inner',[])

def ast_features(document):
    declarations=[]
    for decl in document.get('inner',[]):
        loc=decl.get('loc') or {}; begin=(decl.get('range') or {}).get('begin') or {}
        loc=loc.get('expansionLoc',loc);begin=begin.get('expansionLoc',begin)
        if loc.get('includedFrom') or begin.get('includedFrom'):continue
        filename=loc.get('file') or begin.get('file')
        if filename and (not filename.startswith('/src/') or '/runtime/' in filename):continue
        if 'offset' not in loc and not filename:continue
        if decl.get('kind') not in DECLS:continue
        if decl.get('kind')=='FunctionDecl' and not any(c.get('kind')=='CompoundStmt' for c in children(decl)):continue
        declarations.append(decl)
    bindings={};names={};ranks=collections.Counter()
    def register(n):
        kind=n.get('kind','unknown')
        if kind in DECLS and n.get('id'):
            token=kind+str(ranks[kind]);ranks[kind]+=1;bindings[n['id']]=token
            if n.get('name'):names.setdefault(n['name'],token)
        for c in children(n):register(c)
    for d in declarations:register(d)
    counts=collections.Counter();edges=collections.Counter();ops=collections.Counter()
    operator_pairs=collections.Counter();controls=collections.Counter();memory=collections.Counter()
    memory_shapes=[];depth=0
    def norm_type(value):
        return re.sub(r'\b[A-Za-z_]\w*\b',lambda m:names.get(m[0],m[0]),value)
    def walk(n,parent=None,level=0,address=False,strict=False,count=True):
        nonlocal depth
        kind=n.get('kind','unknown');opcode=n.get('opcode')
        if count:
            counts[kind]+=1;depth=max(depth,level)
            if parent:edges[parent+'->'+kind]+=1
            if opcode:ops[opcode]+=1
            if kind in CONTROL:controls[kind]+=1
            if kind=='ArraySubscriptExpr':memory['array_subscript']+=1
            if kind=='UnaryOperator' and opcode=='*':memory['pointer_dereference']+=1
            if kind=='UnaryOperator' and opcode=='&':memory['address_of']+=1
            if kind=='MemberExpr':memory['arrow_member' if n.get('isArrow') else 'dot_member']+=1
            if '*' in (n.get('type') or {}).get('qualType','') and kind in ('VarDecl','ParmVarDecl'):memory['pointer_declaration']+=1
            if kind=='ArraySubscriptExpr':
                def index_ops(x):
                    found=set()
                    if x.get('opcode'):found.add(x['opcode'])
                    for c in children(x):found.update(index_ops(c))
                    return found
                index=children(n)[1] if len(children(n))>1 else {}
                present=index_ops(index)
                if '&' in present:memory['masked_index']+=1
                if '%' in present:memory['modulo_index']+=1
                if '*' in present:memory['multiplied_index']+=1
                if '+' in present or '-' in present:memory['offset_index']+=1
                if not present:memory['direct_index']+=1
            if opcode:
                for c in children(n):
                    if c.get('opcode'):operator_pairs[opcode+'->'+c['opcode']]+=1
        attrs={}
        for key in ('opcode','castKind','isArrow','storageClass','tagUsed','valueCategory'):
            if key in n:attrs[key]=n[key]
        typ=n.get('type') or {}
        if typ.get('qualType'):attrs['type']=norm_type(typ['qualType'])
        if kind in DECLS and n.get('id') in bindings:attrs['binding']=bindings[n['id']]
        ref=n.get('referencedDecl') or {}
        if ref:attrs['ref']=bindings.get(ref.get('id'),names.get(ref.get('name'),ref.get('name','external')))
        if kind=='MemberExpr':attrs['member']=bindings.get(n.get('referencedMemberDecl'),names.get(n.get('name'),n.get('name')))
        in_address=address or kind=='ArraySubscriptExpr'
        if 'value' in n and (strict or in_address):attrs['value']=n['value']
        shape=[kind,attrs,[walk(c,kind,level+1,in_address,strict,count) for c in children(n)]]
        if count and kind=='ArraySubscriptExpr':memory_shapes.append(sha(shape))
        return shape
    shapes=[walk(d) for d in declarations]
    strict=[walk(d,strict=True,count=False) for d in declarations]
    return {'feature_version':FEATURE_VERSION,'node_counts':dict(counts),'node_count':sum(counts.values()),
        'edge_counts':dict(edges),'max_depth':depth,'structure_hash':sha(shapes),'strict_ast_hash':sha(strict),
        'defined_functions':sum(d['kind']=='FunctionDecl' for d in declarations),
        'loop_count':sum(counts[k] for k in ('ForStmt','WhileStmt','DoStmt')),
        'operator_counts':dict(ops),'operator_pair_counts':dict(operator_pairs),'control_flow_counts':dict(controls),
        'memory_access_counts':dict(memory),'memory_access_shapes':sorted(set(memory_shapes)),
        'normalization':'v3: main-file declarations, alpha-renamed bindings/types; retain types/control/operators and address constants; omit ordinary scalar literal values; excludes runtime/system definitions',
        'alias_analysis':'syntactic pointer/address patterns only; no claim of semantic alias proof'}

def pass_activity(stderr):
    sequence=PASS.findall(stderr)
    changed=[name for name,unit in CHANGED.findall(stderr) if name!='[Initial IR]' and 'omitted because no change' not in unit]
    # Only the actual "IR Dump After ..." records from print-changed count as changes.
    return {'pass_names':sorted(set(sequence)),'pass_counts':dict(collections.Counter(sequence)),
        'pass_sequence_hash':sha(sequence),'pass_set_hash':sha(sorted(set(sequence))),'pass_events':len(sequence),
        'changed_pass_counts':dict(collections.Counter(changed)), 'changed_pass_names':sorted(set(changed)),
        'interpretation':'invoked and IR-changing passes reported separately; not source coverage'}
