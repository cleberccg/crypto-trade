"""Static source inventory: never imports legacy models/settings or opens MariaDB."""
import ast
import json
from pathlib import Path

def inventory(root):
    tables=[]
    for folder in ('database','execution_manager','research','notifications','scheduler','jobs'):
        for path in sorted((root/folder).glob('*.py')):
            try: tree=ast.parse(path.read_text(encoding='utf-8-sig'))
            except (SyntaxError,UnicodeError): continue
            for cls in (n for n in tree.body if isinstance(n,ast.ClassDef)):
                name=next((n.value.value for n in cls.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='__tablename__' for t in n.targets) and isinstance(n.value,ast.Constant)),None)
                if name:
                    columns=[{'name':n.target.id,'definition':ast.unparse(n.value),'line':n.lineno} for n in cls.body if isinstance(n,ast.AnnAssign) and isinstance(n.target,ast.Name)]
                    tables.append({'table':name,'class':cls.name,'file':str(path.relative_to(root)),'line':cls.lineno,'columns':columns,
                        'constraints':[ast.unparse(n) for n in cls.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='__table_args__' for t in n.targets)]})
    return {'method':'AST_ONLY_NOT_LIVE_SCHEMA','tables':tables,'limitations':['Views, triggers, procedures, actual indexes and row counts require a consistent read-only database export.','FLOAT financial fields in legacy source require exact decimal validation before financial trust.']}
if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]
    result=inventory(root)
    (root/'docs/phase2/schema_inventory.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf-8')
    print('Static inventory:',len(result['tables']),'table definitions; no database connection.')
