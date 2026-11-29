"""Run from any directory: python tests/contracts/validate_contracts.py.
Dependencies: PyYAML, jsonschema. No model runtime required.
"""
from pathlib import Path
import json
import yaml
from jsonschema import Draft202012Validator, FormatChecker

root = Path(__file__).resolve().parents[2]
contract = root / 'contracts'
schema = json.loads((contract / 'ai-result.schema.json').read_text(encoding='utf-8'))
example = json.loads((contract / 'examples/ai-result.example.json').read_text(encoding='utf-8'))
api = yaml.safe_load((contract / 'openapi.yaml').read_text(encoding='utf-8'))
Draft202012Validator.check_schema(schema)
v = Draft202012Validator(schema, format_checker=FormatChecker())
v.validate(example)
assert api['openapi'] == '3.1.0'
assert all(k.startswith('/api/v1/') for k in api['paths'])
for path, operations in api['paths'].items():
    for operation in operations.values():
        expected = [] if path == '/api/v1/auth/login' else [{'bearerAuth': []}]
        assert operation.get('security', api['security']) == expected, path
# Check internal component refs and external JSON Schema file references.
def check_refs(value):
    if isinstance(value, dict):
        if '$ref' in value:
            r = value['$ref']
            if r.startswith('#/components/schemas/'):
                assert r.split('/')[-1] in api['components']['schemas'], r
            elif r.startswith('./'):
                assert (contract / r[2:]).is_file(), r
        for x in value.values():
            check_refs(x)
    elif isinstance(value, list):
        for x in value:
            check_refs(x)
check_refs(api)
invalid = json.loads(json.dumps(example))
invalid['hypotheses'][0]['recognition_status'] = 'confirmed'
assert list(v.iter_errors(invalid)), 'AI cannot assert human confirmation'
assert len({d['detection_id'] for d in example['detections']}) == len(example['detections'])
assert all(c['estimated_quantity'] == len(c['hypothesis_ids']) for c in example['counts'])
print(f'OK: schema, example, negative case, references; {len(api["paths"])} API paths')
