// Logo and name lookups used by the page. Invented harness ids only.
const test=require("node:test");
const assert=require("node:assert/strict");
const {RewindLogos}=require("../web/logos.js");

test("known harnesses keep their product names",()=>{
  assert.equal(RewindLogos.harnessName("claude"),"Claude");
  assert.equal(RewindLogos.harnessName("codex"),"Codex");
});
test("an unknown harness id can never carry markup into a label",()=>{
  for(const id of ["new<img src=x onerror=alert(1)>","a\"b'c&d","<script>","x".repeat(80)]){
    const name=RewindLogos.harnessName(id);
    assert.doesNotMatch(name,/[<>"'&]/,id);
    assert.ok(name.length<=32,id);
  }
  assert.equal(RewindLogos.harnessName("my_agent-2"),"My_agent-2");
  assert.equal(RewindLogos.harnessName(undefined),"Agent");
  assert.equal(RewindLogos.harnessName("<>"),"Agent");
});
