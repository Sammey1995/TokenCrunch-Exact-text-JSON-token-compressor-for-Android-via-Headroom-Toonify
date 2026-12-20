// P4-P12 JS regressions; why: parity + verifier/drive holes were JS-side.
import {encode,decode} from '../engine/toon.mjs';
import {parseJsonLossless,strictEqual,JNum} from '../engine/pyvalue.mjs';
import {processText,processBytes,hasCcrMarker} from '../engine/pipeline.mjs';
import {recoverTable,recoveryEqual} from '../engine/recovery.mjs';
import {verifyClaim} from '../engine/verify.mjs';
import {spawnSync} from 'node:child_process';
let P=0,F=0;const check=(n,ok,d='')=>{ok?P++:F++;console.log(`${ok?'PASS':'FAIL'} ${n} ${ok?'':d}`)};
const throws=(f,r=/./)=>{try{f();return false}catch(e){return r.test(e.message)}};
const doc=j=>parseJsonLossless(j).value;
for(const j of ['{"":[{"id":1},{"id":2}]}','{"":1}','{"":[[1],[2]],"z":2}'])
 check('0519 '+j,strictEqual(decode(encode(doc(j))),doc(j)),encode(doc(j)));
check('0468',throws(()=>decode('a: 1e999'),/non_finite/));
check('0469',throws(()=>decode('x: [1,,3]'),/empty_cell/));
check('0424 dup',throws(()=>recoverTable('[1]{a:int,a:int}\n999,1'),/duplicate/));
check('0424 ghost',!recoveryEqual(recoverTable('[1]{a:int,ghost:int?}\n1,'),doc('[{"a":1}]')));
check('0288 row',recoveryEqual(recoverTable('[2]{a:int,b:int?}\n1,2\n3,'),doc('[{"a":1,"b":2},{"a":3}]')));
check('0425 lax',throws(()=>recoverTable('[1]{a:int}\n1_000')));
check('0447',hasCcrMarker('_ccr_dropped: 1','x')&&hasCcrMarker('<<ccr:ABCD1234,s,1>>'.repeat(3),'<<ccr:ABCD1234,s,1>>'));
check('0520 exact',!strictEqual(JNum.int(9007199254740993n),JNum.float(9007199254740992))
 && strictEqual(JNum.int(9007199254740992n),JNum.float(9007199254740992)));
check('0335 mode',processText({job_id:1,mode:'TOON',text:'{"a":1}'}).record.reason_code==='protocol-invalid-job');
check('0446 NaN jsonl',processText({job_id:1,mode:'toon',text:'NaN\nNaN\n'}).record.reason_code==='non-finite-json');
check('0397 false BOM',processBytes({job_id:1,mode:'toon',bytes:new Uint8Array([0xFF,0xBB,0,0,0x61])}).record.reason_code==='binary-content');
// genuine BOM + minified verify (0507), dup loss (0506), throws (0509)
const pretty=JSON.stringify({rows:Array.from({length:30},(_,i)=>({id:i,name:'item-'+i,ok:true}))},null,2);
const ok=processText({job_id:1,mode:'toon',text:'\ufeff'+pretty});
check('0507 BOM genuine',ok.record.status==='OK'&&verifyClaim('toon','\ufeff'+pretty,ok.output).valid,ok.record.status);
const mini=processText({job_id:1,mode:'toon',text:pretty,allow_minified_json:true});
check('0507 minified form',verifyClaim('toon',pretty,JSON.stringify(JSON.parse(pretty))).valid);
check('0506 dup loss',!verifyClaim('toon','{"s":11111,"s":22222,"pad":"'+'x '.repeat(50)+'"}','s: 22222').valid);
check('0509 null verdict',verifyClaim('toon',null,'x').valid===false);
check('0509 depth',verifyClaim('toon','['.repeat(250)+'1'+']'.repeat(250),'x').valid===false);
check('0520 verify tamper',!verifyClaim('toon',JSON.stringify({a:'x'.repeat(200)}) .replace('"x','"account":9007199254740993,"p":"x'),
  'account: 9007199254740992.0\np: '+'x'.repeat(200)).valid);
// drive 0411/0508 real subprocess
const input=['[]','"str"','{"mode":"toon","text":"{}"}',
 JSON.stringify({job_id:9,mode:'toon',text:pretty,allow_minified_json:true}),
 JSON.stringify({job_id:10,mode:'toon',text:pretty,allow_minified_json:'yes'})].join('\n')+'\n';
const r=spawnSync('node',[new URL('../drive.mjs',import.meta.url).pathname],{input,encoding:'utf8'});
const lines=r.stdout.trim().split('\n').map(l=>JSON.parse(l));
check('0411 ids',lines.every(l=>'job_id' in l)&&lines.slice(0,3).every(l=>l.job_id===-1),r.stdout.slice(0,300));
check('0508 flag honoured/typed',lines[3].stages.some(s=>s.startsWith('minified-json:'))&&lines[4].reason_code==='protocol-invalid-job',JSON.stringify(lines[3].stages));
console.log(`TOTAL PASS=${P} FAIL=${F}`);process.exit(F?1:0);
