import copy
import io
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from pipeline.exploration import ast_features,pass_activity
from pipeline.coverage import parse_lcov,summarize_lcov,complementarity
from pipeline.evaluation_metrics import reviewed_bugs,metric_case
from pipeline.common import save

def tree(variable='a',function='f',typ='unsigned int',mask='63'):
 return {'inner':[{'kind':'FunctionDecl','id':'func-'+function,'name':function,'loc':{'file':'/src/test.c','offset':0},'type':{'qualType':typ+' (void)'},'inner':[
 {'kind':'CompoundStmt','inner':[{'kind':'VarDecl','id':'var-'+variable,'name':variable,'type':{'qualType':typ+'[64]'}},
 {'kind':'ArraySubscriptExpr','type':{'qualType':typ},'inner':[{'kind':'DeclRefExpr','referencedDecl':{'id':'var-'+variable,'name':variable}},
 {'kind':'BinaryOperator','opcode':'&','inner':[{'kind':'IntegerLiteral','value':'7'},{'kind':'IntegerLiteral','value':mask}]}]}]}]}]}

def test_ast_alpha_renaming_keeps_types_and_address_constants():
 a=ast_features(tree());b=ast_features(tree('renamed','renamed_function'))
 assert a['structure_hash']==b['structure_hash']
 assert a['structure_hash']!=ast_features(tree(typ='int'))['structure_hash']
 assert a['structure_hash']!=ast_features(tree(mask='31'))['structure_hash']
 assert a['memory_access_counts']['masked_index']==1
 assert a['defined_functions']==1 and a['node_count']>5

def test_ast_header_runtime_exclusion():
 doc=tree();header=copy.deepcopy(doc['inner'][0]);header['loc']={'file':'/src/runtime/csmith.h','offset':0};doc['inner'].append(header)
 assert ast_features(doc)['defined_functions']==1
 header['loc']={'file':'/usr/include/stdio.h','includedFrom':{'file':'/src/test.c'}}
 assert ast_features(doc)['defined_functions']==1

def test_invoked_is_not_changed_and_template_pass_names_are_preserved():
 text='''Running pass: NoOpPass on main (3 instructions)
*** IR Dump After NoOpPass on main omitted because no change ***
Running pass: InstCombinePass on main (3 instructions)
*** IR Dump After InstCombinePass on main ***
Running pass: RequireAnalysisPass<llvm::GlobalsAA, llvm::Module> on [module]
'''
 r=pass_activity(text)
 assert r['pass_events']==3
 assert 'RequireAnalysisPass<llvm::GlobalsAA, llvm::Module>' in r['pass_names']
 assert r['changed_pass_counts']=={'InstCombinePass':1}

def coverage(hits,identity='same'):
 text='SF:/build/source/llvm/lib/Transforms/Vectorize/LoopVectorize.cpp\nDA:1,1\nLF:1\nLH:1\n'
 for index,count in enumerate(hits):text+=f'BRDA:1,0,{index},{count}\n'
 text+=f'BRF:2\nBRH:{sum(int(x)>0 for x in hits)}\nFNF:0\nFNH:0\nend_of_record\n'
 report=parse_lcov(io.StringIO(text));report['measurement_identity']=identity;return report

def test_lcov_uses_real_outcomes_and_unique_contribution():
 a,b=coverage([1,0]),coverage([0,1])
 assert summarize_lcov(a)['branch_coverage']==.5
 assert summarize_lcov(a)['line_coverage']==1
 r=complementarity({'csmith':a,'featurefuzz':b})
 assert r['methods']['csmith']['branches']['unique_contribution']==1
 assert r['pairs'][0]['branches']['union']==2
 assert r['pairs'][0]['branches']['gain_over_best']==1
 assert complementarity({'csmith':a})['methods']['csmith']['branches']['unique_contribution'] is None
 with pytest.raises(ValueError,match='differs'):complementarity({'a':a,'b':coverage([0,1],'different')})

def test_reproducibility_does_not_establish_root_causes(tmp_path):
 records=[{'case_id':'one','evaluation':{'failures':[{'eligible':True,'reproducible':True}]}}]
 assert reviewed_bugs(tmp_path,records,{'one'})['unique_miscompilation_root_causes'] is None
 save(tmp_path/'reviews.json',[{'case_id':'one','root_cause_id':'LLVM-loop-1','evidence':'local audited report','reviewer':'human'}])
 reviewed=reviewed_bugs(tmp_path,records,{'one'})
 assert reviewed['unique_miscompilation_root_causes']==1 and reviewed['confirmed_bugs']==0
 save(tmp_path/'reviews.json',[{'case_id':'one','root_cause_id':'bad','confirmed':True}])
 assert reviewed_bugs(tmp_path,records,{'one'})['reviewed_reproducible_cases']==0
