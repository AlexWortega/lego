"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const R = require("./engine.js");
const programs = require("./programs.json");

assert.deepEqual(R.rows, programs.rows);
assert.deepEqual(R.columns, programs.columns);
const expectedContacts = { b: [true, false], "0": [true, true], "1": [false, true] };
for (const [symbol, expected] of Object.entries(expectedContacts)) {
  const {front, rear} = R.contacts(symbol);
  assert.deepEqual([front, rear], expected);
}
const stats = {addresses: R.rows.length, fully_selected_rule_cases: 0, unselected_state_cases: 0,
               invalid_pin_patterns_detected: 0, paper_reader_symbols: 3, indexed_edges: 0, programs: {}};

for (const address of R.rows) {
  const [incoming, symbol] = address;
  for (const write of ["=", "b", "0", "1"]) for (const move of ["L", "R"]) {
    for (const next of ["A", "B", "C", null]) {
      const rule = [write, move, next];
      const board = {...programs.presets.increment.rules, [address]: rule};
      assert.deepEqual(R.decode(R.pins(rule)), rule);
      const original = "b" + symbol + "b";
      const m = new R.Machine(board, original, 1, incoming);
      m.advance();
      assert.equal(m.pending.row, address);
      assert.equal(m.head, 1);
      assert.equal(m.tape.join(""), original);
      m.advance();
      assert.equal(m.state, next);
      assert.equal(m.tape.join(""), original);
      m.advance();
      assert.equal(m.head, 1);
      const result = "b" + (write === "=" ? symbol : write) + "b";
      assert.equal(m.tape.join(""), result);
      m.advance();
      assert.equal(m.head, move === "L" ? 0 : 2);
      assert.equal(m.tape.join(""), result);
      assert.equal(m.cycles, 1);
      assert.equal(m.phase, 4);
      if (next === null) {
        m.turn();
        assert.equal(m.cycles, 1);
        stats.unselected_state_cases++;
      } else stats.fully_selected_rule_cases++;
    }
  }
}
for (let mask = 0; mask < 128; mask++) {
  const line = Array.from({length:7},(_,i)=>!!(mask & (1<<i)));
  const invalid = line.slice(0,3).filter(Boolean).length>1 || line.slice(4).filter(Boolean).length>1;
  if (invalid) { assert.throws(()=>R.decode(line)); stats.invalid_pin_patterns_detected++; }
  else assert.deepEqual(R.pins(R.decode(line)),line);
}
for (const move of ["L","R"]) {
  const m = new R.Machine({...programs.presets.increment.rules, A0:["1",move,"B"]},"0",0);
  m.turn(); assert.equal(m.edge,move); assert.equal(m.head,0); assert.equal(m.tape.join(""),"1");
  m.turn(); assert.equal(m.cycles,1); stats.indexed_edges++;
}

for (const [id, preset] of Object.entries(programs.presets)) {
  let examples = 0, trace;
  for (let length=1; length<=8; length++) for(let value=0; value<(1<<length); value++) {
    const input = value.toString(2).padStart(length,"0");
    const head = programs.start_cell, count=programs.tape_cells;
    const m = new R.Machine(preset.rules, R.wordSetup(input,count,head),head);
    const history=[];
    for(let i=0;i<40;i++) {
      m.turn();
      assert.equal(m.edge,null);
      history.push(m.last);
      if(R.atReturn(m) || m.state===null) break;
    }
    assert.ok(R.atReturn(m) || m.state===null, "Demo must reach its observation stop");
    let result, resultStart = head;
    if(id==="parity") result=input+(input.split("1").length-1)%2;
    else {
      result = (value+1).toString(2).padStart(length,"0");
      resultStart -= result.length-length;
    }
    assert.equal(m.tape.join(""),R.wordSetup(result,count,resultStart));
    if(id!=="filmed") assert.equal(m.head,resultStart);
    if(input===preset.input) trace={input,result,turns:m.cycles,final_head:m.head,
      stop:m.state===null?"unselected state":"C-to-A breakpoint",
      addresses:history.map(x=>x.row), directions:history.map(x=>x.move).join("")};
    examples++;
  }
  stats.programs[id]={inputs_checked:examples,lengths:"1–8 bits, including leading zeros",demonstration:trace};
}
const json=JSON.stringify(stats,null,2)+"\n";
if(process.argv.length===3) fs.writeFileSync(path.resolve(process.argv[2]),json);
else process.stdout.write(json);
