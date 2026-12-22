/**
 * The input of tools/frame_tie.py: Ghidra's functions of OROCHI_Z.exe with their exact bodies, every flow reference
 * out of an instruction, the references that take a function's address, and the instructions no function holds.
 *
 *   analyzeHeadless work/ghidra proj -process OROCHI_Z.exe -noanalysis -readOnly -scriptPath tools/ghidra \
 *       -postScript DumpCensus.java work/ghidra/census.txt
 *
 * Lines (hex addresses, no 0x):
 *   F entry            a function; the B lines after it are its body
 *   B lo hi            one address range of the body, hi inclusive
 *   C site target      a call (computed or direct) from the instruction at site
 *   J site target      a jump from site that leaves the function's body, or lands inside it but not at an instruction
 *                      Ghidra decoded as one (a jump into the middle of an instruction)
 *   T target from      a reference that is not a flow (data, a pointer, an immediate) to a function's entry
 *   U lo hi            instructions outside every function, hi inclusive
 */
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.io.*;

public class DumpCensus extends GhidraScript {
    private static String hex(Address a) {
        return Long.toHexString(a.getOffset());
    }

    @Override
    public void run() throws Exception {
        PrintWriter w = new PrintWriter(new BufferedWriter(new FileWriter(getScriptArgs()[0])));
        Listing listing = currentProgram.getListing();
        FunctionManager fm = currentProgram.getFunctionManager();
        ReferenceManager rm = currentProgram.getReferenceManager();
        for (Function f : fm.getFunctions(true)) {
            AddressSetView body = f.getBody();
            w.println("F " + hex(f.getEntryPoint()));
            for (AddressRange r : body)
                w.println("B " + hex(r.getMinAddress()) + " " + hex(r.getMaxAddress()));
            InstructionIterator ii = listing.getInstructions(body, true);
            while (ii.hasNext()) {
                Instruction ins = ii.next();
                for (Reference r : ins.getReferencesFrom()) {
                    Address to = r.getToAddress();
                    if (!to.isMemoryAddress())
                        continue;
                    RefType t = r.getReferenceType();
                    if (t.isCall())
                        w.println("C " + hex(ins.getAddress()) + " " + hex(to));
                    else if (t.isJump() && (!body.contains(to) || listing.getInstructionAt(to) == null))
                        w.println("J " + hex(ins.getAddress()) + " " + hex(to));
                }
            }
            for (Reference r : rm.getReferencesTo(f.getEntryPoint())) {
                if (r.getReferenceType().isFlow() || !r.getFromAddress().isMemoryAddress())
                    continue;
                w.println("T " + hex(f.getEntryPoint()) + " " + hex(r.getFromAddress()));
            }
        }
        Address lo = null, hi = null;
        InstructionIterator all = listing.getInstructions(true);
        while (all.hasNext()) {
            Instruction ins = all.next();
            if (fm.getFunctionContaining(ins.getAddress()) != null)
                continue;
            if (lo != null && ins.getAddress().equals(hi.next())) {
                hi = ins.getMaxAddress();
                continue;
            }
            if (lo != null)
                w.println("U " + hex(lo) + " " + hex(hi));
            lo = ins.getAddress();
            hi = ins.getMaxAddress();
        }
        if (lo != null)
            w.println("U " + hex(lo) + " " + hex(hi));
        w.close();
    }
}
