import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import pandas as pd
import pytest
from formula import Expression
from form_from_xlsx import html_form_scripts, check_syntax


def node(script):
    executable=os.getenv('NODE_BIN') or shutil.which('node')
    if not executable:
        pytest.skip('Node.js is required for browser-calculation tests')
    result=subprocess.run([executable,'-e',script],text=True,capture_output=True,check=True)
    return json.loads(result.stdout)


@pytest.mark.parametrize('expr,expected', [('2^3^2',512),('1<=2',True),('2>=2',True),('2!=3',True),('2=2',True),('1 & 0',0),('SQRT(9)+ABS(-2)',5),('LOG(1)+TRUNC(2.8)',2)])
def test_formula_operators(expr,expected):
    assert node('console.log(JSON.stringify('+Expression(expr).js+'))') == expected


@pytest.mark.parametrize('expr',['A.constructor(1)', 'process.exit()', 'A;B', 'A[0]', 'ALERT(1)', 'A +', 'A === B'])
def test_formula_rejects_arbitrary_javascript(expr):
    with pytest.raises(ValueError): Expression(expr)


def test_string_literals_are_not_dependencies():
    assert Expression("_PATIENT_SEX = 'M'").references == ['_PATIENT_SEX']


def make_frame(specs):
    rows=[]
    for code,calc,step in specs:
        row={k:'' for k in ['code','calc','logic','textarea','upper','lower','upper2','upper3','upper4','lower2','lower3','lower4']}
        row.update(code=code,calc=calc,type='numeric',precision=step)
        rows.append(row)
    return pd.DataFrame(rows)


def generated_program(specs, values):
    frame=make_frame(specs)
    helpers=Path('templates/record_form.html').read_text()
    start=helpers.index('function toNum(')
    end=helpers.index('\n}',helpers.index('function roundToStep('))+2
    elements={code:{'value':str(values.get(code,'')),'step':str(step)} for code,_,step in specs}
    prelude='const elements='+json.dumps(elements)+''';
    for(const value of Object.values(elements)) value.addEventListener=()=>{};
    const document={getElementById(id){return elements[id]||(elements[id]={value:'',innerHTML:'',style:{},addEventListener(){}})}};
    '''
    return prelude+helpers[start:end]+'\n'+html_form_scripts(frame)


def test_zero_is_kept_and_invalid_results_clear_stale_values():
    code=generated_program([('A','',.1),('B','A - A',.1),('C','1 / A',.1)],{'A':2})
    code+="onInput_A(); const zero=elements.B.value; elements.A.value='0'; onInput_A(); console.log(JSON.stringify([zero,elements.C.value]));"
    assert node(code)==[0,'']


def test_clearing_input_clears_dependents():
    code=generated_program([('A','',.1),('B','A * 2',.1)],{'A':2})
    code+="elements.A.value=''; onInput_A(); console.log(JSON.stringify(elements.B.value));"
    assert node(code)==''


def test_long_chain_exceeds_old_five_level_limit():
    specs=[('A0','',1)]+[(f'A{i}',f'A{i-1}+1',1) for i in range(1,12)]
    code=generated_program(specs,{'A0':0})
    assert node(code+'console.log(JSON.stringify(elements.A11.value));')==11


def test_alias_cycle_preserves_imported_value():
    code=generated_program([('RA_AREA','RA_AREA_F',1),('RA_AREA_M','RA_AREA',.1),('RA_AREA_F','RA_AREA_M',.1)],{'RA_AREA':41.8})
    assert node(code+'console.log(JSON.stringify(Number(elements.RA_AREA.value)));')==41.8


def test_rounding_uses_actual_step():
    code=generated_program([('A','',.5)],{})
    assert node(code+'console.log(JSON.stringify([roundToStep(1.26,0.5),roundToStep(1.23,0.05)]));')==[1.5,1.25]


def test_duplicate_field_ids_are_rejected():
    frame=make_frame([('A','',1),('A','',1)])
    assert 'Duplicate code' in check_syntax(frame)
