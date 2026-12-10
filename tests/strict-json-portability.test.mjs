import test from 'node:test';
import assert from 'node:assert/strict';
import {strictJson} from '../src/evidence-receiver/strict.mjs';
const NodeBuffer=globalThis.Buffer;
const inBrowser=fn=>{const before=globalThis.Buffer;try{globalThis.Buffer=undefined;return fn();}finally{globalThis.Buffer=before;}};
const reject=fn=>assert.throws(fn,/Confidential evidence BLOCKED/);
const encoder=new TextEncoder();
test('Node legacy Buffer and string input agree at exact UTF-8 boundary',()=>{
 for(const source of ['"abc"','"é"','"漢"','"😀"','"\ud800"','"\udc00"','"\ud800a"']){
  const n=NodeBuffer.byteLength(source);
  assert.equal(strictJson(source,n),JSON.parse(source));reject(()=>strictJson(source,n-1));
  const raw=NodeBuffer.from(source);assert.equal(strictJson(raw,n),JSON.parse(raw.toString('utf8')));reject(()=>strictJson(raw,n-1));
 }
});
test('browser string exact UTF-8 limit without Buffer',()=>inBrowser(()=>{
 for(const source of ['"abc"','"é"','"漢"','"😀"','"\ud800"','"\udc00"','"\ud800a"']){
  const n=NodeBuffer.byteLength(source);assert.equal(strictJson(source,n),JSON.parse(source));reject(()=>strictJson(source,n-1));
 }
}));
test('browser raw view respects byteOffset byteLength and fatal UTF-8',()=>inBrowser(()=>{
 const raw=encoder.encode('x"😀"y').subarray(1,-1);
 assert.equal(strictJson(raw,raw.byteLength),'😀');reject(()=>strictJson(raw,raw.byteLength-1));
 for(const bad of [[34,0xc0,0xaf,34],[34,0xed,0xa0,0x80,34],[34,0xf0,0x9f,34]])reject(()=>strictJson(Uint8Array.from(bad)));
}));
test('raw Uint8Array supports the same fatal decode with Buffer present',()=>{
 assert.equal(strictJson(encoder.encode('"é"')),'é');reject(()=>strictJson(Uint8Array.of(34,255,34)));
});
test('browser preserves duplicate prototype finite and trailing-input rejection',()=>inBrowser(()=>{
 assert.equal(strictJson(encoder.encode('{"a":1}')).a,1);
 for(const s of ['{"a":1,"a":2}','{"a":1,"\\u0061":2}','{"__proto__":1}','{"constructor":1}','{"prototype":1}','1e309','true false'])reject(()=>strictJson(encoder.encode(s)));
}));
test('default evidence byte node and depth limits remain exact',()=>{
 assert.equal(strictJson('"'+'a'.repeat(65534)+'"').length,65534);reject(()=>strictJson('"'+'a'.repeat(65535)+'"'));
 assert.equal(strictJson(JSON.stringify(Array(4095).fill(0))).length,4095);reject(()=>strictJson(JSON.stringify(Array(4096).fill(0))));
 assert.equal(strictJson('['.repeat(16)+'0'+']'.repeat(16)).length,1);reject(()=>strictJson('['.repeat(17)+'0'+']'.repeat(17)));
});
test('legacy raw BOM handling and exact provenance strings remain unchanged',()=>{
 const source='{"clock":"9007199254740993","price":"1.0000000000000001"}';
 const bytes=NodeBuffer.concat([NodeBuffer.from([239,187,191]),NodeBuffer.from(source)]);
 const result=strictJson(bytes);assert.equal(result.clock,'9007199254740993');assert.equal(result.price,'1.0000000000000001');assert.equal(Object.getPrototypeOf(result),null);
});
test('unsupported raw types refused',()=>{
 for(const x of [new ArrayBuffer(4),new DataView(new ArrayBuffer(4)),new Uint16Array(2),[34,34],null,{}])reject(()=>strictJson(x));
});
