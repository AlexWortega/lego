"use strict";

/* Ridel's three-position pegs, seven outputs and nine row addresses.
   Motion commands describe the head relative to the tape. */
const Ridel = (() => {
  const rows = ["A1", "A0", "Ab", "B1", "B0", "Bb", "C1", "C0", "Cb"];
  const columns = ["1", "0", "b", "reverse", "A", "B", "C"];
  const phases = ["Ready", "Read tape", "Read board", "Write tape", "Move tape"];
  // Representative stops on the original timing chart (paper, p. 13).
  // Events overlap on the actual shaft. These stops illustrate their order.
  const degrees = [300, 25, 150, 205, 300];

  function pins(rule) {
    const [write, move, next] = rule;
    if (!["=", "b", "0", "1"].includes(write) || !["R", "L"].includes(move) ||
        ![null, "A", "B", "C"].includes(next)) throw Error("Invalid rule.");
    return columns.map(c => c === write || c === next || (c === "reverse" && move === "L"));
  }

  function decode(pattern) {
    if (pattern.length !== 7 || pattern.some(pin => typeof pin !== "boolean"))
      throw Error("Each row needs seven pin positions.");
    const writes = columns.slice(0, 3).filter((_, i) => pattern[i]);
    const states = columns.slice(4).filter((_, i) => pattern[4 + i]);
    if (writes.length > 1 || states.length > 1)
      throw Error("Fit at most one writer pin and at most one next-state pin in each row.");
    return [writes[0] || "=", pattern[3] ? "L" : "R", states[0] || null];
  }

  function contacts(symbol) {
    if (!["b", "0", "1"].includes(symbol)) throw Error("Unknown cell symbol.");
    return {front: symbol !== "1", rear: symbol !== "b"};
  }

  function wordSetup(word, count, head) {
    if (!/^[01]+$/.test(word) || head < 0 || head + word.length > count)
      throw Error("The binary word must fit on the tape from the chosen cell.");
    const tape = Array(count).fill("b");
    tape.splice(head, word.length, ...word);
    return tape.join("");
  }

  class Machine {
    constructor(board, tape, head, state = "A") {
      if (!/^[b01]+$/.test(tape) || !Number.isInteger(head) || head < 0 ||
          head >= tape.length || !["A", "B", "C"].includes(state)) throw Error("Invalid initial position.");
      this.board = Object.fromEntries(rows.map(k => [k, pins(board[k])]));
      this.tape = Array.from(tape);
      this.head = head;
      this.state = state;
      this.phase = 0;
      this.cycles = 0;
      this.edge = null;
      this.pending = null;
      this.last = null;
    }

    advance() {
      if (this.edge || (this.phase === 4 && this.state === null)) return;
      this.phase = this.phase % 4 + 1;
      if (this.phase === 1) {
        const read = this.tape[this.head];
        this.pending = {head: this.head, state: this.state, read, row: this.state + read};
      } else if (this.phase === 2) {
        const [write, move, next] = decode(this.board[this.pending.row]);
        Object.assign(this.pending, {write, move, next});
        this.state = next;
      } else if (this.phase === 3) {
        if (this.pending.write !== "=") this.tape[this.head] = this.pending.write;
      } else {
        const target = this.head + (this.pending.move === "R" ? 1 : -1);
        if (target < 0 || target >= this.tape.length) this.edge = this.pending.move;
        else this.head = target;
        this.cycles++;
        this.last = {...this.pending, cycle: this.cycles, target, tape: this.tape.join("")};
      }
    }

    turn() {
      if (this.edge || (this.phase === 4 && this.state === null)) return;
      const start = this.cycles;
      while (this.cycles === start) this.advance();
    }
  }

  function atReturn(machine) {
    return machine.phase === 4 && machine.last.state === "C" && machine.last.next === "A";
  }
  return {rows, columns, phases, degrees, pins, decode, contacts, wordSetup, Machine, atReturn};
})();
if (typeof module !== "undefined" && module.exports) module.exports = Ridel;
