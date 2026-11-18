/* TI DSS, G3519 factory commissioning only. No register-level flash driver.
 * Arguments: capture|program, CCXML, helper ELF, helper BIN, output directory;
 * program additionally: expected-before, expected-after, payload, stage index.
 */
importPackage(Packages.com.ti.debug.engine.scripting);
importPackage(Packages.com.ti.ccstudio.scripting.environment);
var env = ScriptingEnvironment.instance();
env.setScriptTimeout(25000);
var server = env.getServer("DebugServer.1");
server.setConfig(arguments[1]);
var session = server.openSession(".*CORTEX_M0P");
var output = String(arguments[4]);
var bases = [0, 0x41d00000, 0x41c00000];
var sizes = [0x80000, 0x4000, 0x400]; // NONMAIN configuration only; never command OTP.
var names = ["main", "data", "nonmain"];
var factoryValidated = false;

function bytes(path) {
    return java.nio.file.Files.readAllBytes(new java.io.File(path).toPath());
}
function save(path, data) {
    var file = new java.io.FileOutputStream(path);
    try { file.write(data, 0, data.length); } finally { file.close(); }
}
function read(address, length) {
    if (length % 4) { throw "Unaligned read length"; }
    var values = session.memory.readData(0, address, 32, length / 4);
    var buffer = java.nio.ByteBuffer.allocate(length).order(java.nio.ByteOrder.LITTLE_ENDIAN);
    for (var i = 0; i < values.length; ++i) { buffer.putInt(values[i] | 0); }
    return buffer.array();
}
function equal(a, b, label) {
    if (!java.util.Arrays.equals(a, b)) { throw "Mismatch: " + label; }
}
function guard(nativeFlash) {
    if (!session.target.isHalted()) {
        session.target.halt();
        throw "Unexpected execution outside the read-only diagnostic";
    }
    var pc = session.memory.readRegister("PC");
    var complete = nativeFlash ? 0 : session.symbol.getAddress("blank_check_complete");
    var security = session.memory.readData(0, 0x400b2048, 32);
    var mainProtection = session.memory.readData(0, 0x400b2000, 32);
    var dataProtection = session.memory.readData(0, 0x400b2014, 32);
    print("FACTORY GUARD PC=0x" + pc.toString(16) +
          (nativeFlash ? " native TI algorithm halted" : " diagnostic-complete=0x" + complete.toString(16)) +
          " SECSTATUS=" + security + " FWEPROTMAIN=" + mainProtection + " FWPROTMAINDATA=" + dataProtection);
    // The pre-write context is always the exact verified diagnostic completion.
    // Only immediately after TI's loader may PC be in its lower-SRAM algorithm.
    var pcValid = nativeFlash ? pc >= 0x20200000 && pc < 0x20210000 :
        pc == complete || pc == complete + 2;
    if (!pcValid ||
        security != 1 || mainProtection != 0 || dataProtection != 0) {
        throw "Factory/verified-helper PC/security/bank-mapping guard failed";
    }
}
var helperElf = String(arguments[2]);
var helperBin = String(arguments[3]);
function capture(directory, expected) {
    new java.io.File(directory).mkdirs();
    if (session.memory.readData(0, 0x400b2048, 32) != 1 ||
        session.memory.readData(0, 0x400b2000, 32) != 0 ||
        session.memory.readData(0, 0x400b2014, 32) != 0) {
        throw "Factory security/mapping/protection differs";
    }
    var factory = read(0x41c40000, 128);
    var geometry = java.nio.ByteBuffer.wrap(factory).order(java.nio.ByteOrder.LITTLE_ENDIAN).getInt(0x18);
    if ((geometry & 0xfff) != 512 || ((geometry >>> 12) & 3) != 1 ||
        ((geometry >>> 16) & 0x3ff) != 128 || (geometry >>> 26) != 16) {
        throw "Not the reviewed G3519 flash/SRAM geometry";
    }
    var otp = read(0x41c00400, 1024);
    factoryValidated = true;
    var pc = session.memory.readRegister("PC");
    print("CAPTURE INITIAL PC=0x" + pc.toString(16));
    session.symbol.load(helperElf);
    if (session.symbol.getAddress("__code_start") != 0x20211000) { throw "Helper base differs"; }
    var code = bytes(helperBin);
    session.memory.loadRaw(0, 0x20211000, helperBin, 32, false);
    equal(read(0x20211000, code.length), code, "RAM helper");
    if (session.memory.readRegister("PC") != pc) { throw "PC changed during helper load"; }
    var entry = session.symbol.getAddress("_start");
    if (entry < 0x20211000 || entry >= 0x20211000 + code.length) { throw "Helper entry differs"; }
    session.memory.writeRegister("PC", entry);
    session.memory.writeData(0, 0x20200004, 0, 32);
    session.target.runAsynch();
    // A branch loop, rather than a persistent BKPT, is safe after debug detaches.
    for (var attempt = 0; attempt < 100; ++attempt) {
        java.lang.Thread.sleep(20);
        session.target.halt();
        if (session.memory.readData(0, 0x20200004, 32) == 1) { break; }
        if (attempt == 99) { throw "Blank scan did not finish"; }
        session.target.runAsynch();
    }
    guard();
    var header = session.memory.readData(0, 0x20200000, 32, 8);
    print("BLANK SCAN complete=" + header[1] + " errors=" + header[2] +
          " first-error=0x" + header[3].toString(16) + " watchdog=" + header[7]);
    if (header[0] != 0x424c4e4b || header[1] != 1 || header[2] != 0 ||
        header[3] != 0 || header[4] != 1 || header[5] != 0 || header[6] != 0 || header[7] != 0) {
        throw "Hardware blank scan failed/incomplete";
    }
    var offset = 0;
    for (var region = 0; region < names.length; ++region) {
        var count = sizes[region] / 8;
        var map = read(0x20200020 + offset, count);
        var written = expected ? bytes(expected + "/" + names[region] + ".blank") : null;
        if (written && written.length != count) { throw "Expected map length differs"; }
        var content = java.nio.ByteBuffer.allocate(region == 2 ? 2048 : sizes[region]).array();
        java.util.Arrays.fill(content, -1);
        for (var i = 0; i < count;) {
            var flag = map[i] & 255;
            if (flag != 0 && flag != 1) { throw "Unexpected blank status"; }
            // A programmed all-FF word can pass BLANKVERIFY (SLAU846F 6.3.6).
            // Always read it exactly; canonical FF is only for unused words.
            if (flag == 1 && (!written || written[i] != 2)) { ++i; continue; }
            var start = i++;
            while (i < count && (map[i] == 0 || (written && written[i] == 2))) { ++i; }
            var data = read(bases[region] + start * 8, (i - start) * 8);
            java.lang.System.arraycopy(data, 0, content, start * 8, data.length);
        }
        if (region == 2) {
            equal(read(0x41c00400, 1024), otp, "read-only OTP stability");
            java.lang.System.arraycopy(otp, 0, content, 1024, 1024);
        }
        save(directory + "/" + names[region] + ".blank", map);
        save(directory + "/" + names[region] + ".bin", content);
        offset += count;
    }
    equal(read(0x41c40000, 128), factory, "factory identity stability");
    save(directory + "/factory.bin", factory);
    save(directory + "/secstatus.bin", read(0x400b2048, 4));
    save(directory + "/dhcsr.bin", read(0xe000edf0, 4));
    guard();
    print("BLANK-AWARE CAPTURE COMPLETE: " + directory);
}
function compare(actual, expected) {
    var files = ["main.bin", "main.blank", "data.bin", "data.blank",
                 "nonmain.bin", "nonmain.blank", "factory.bin"];
    for (var i = 0; i < files.length; ++i) {
        var captured = bytes(actual + "/" + files[i]);
        var reference = bytes(expected + "/" + files[i]);
        if (/\.blank$/.test(files[i]) && captured.length == reference.length) {
            for (var word = 0; word < reference.length; ++word) {
                if (captured[word] != 0 && captured[word] != 1) { throw "Invalid captured blank status"; }
                if (reference[word] == 2) { reference[word] = captured[word]; }
            }
        }
        equal(captured, reference, files[i]);
    }
    print("COMPLETE STATE VERIFIED: " + expected);
}
function park() {
    session.target.halt();
    session.symbol.load(helperElf);
    session.options.setString("FlashEraseSelection", "Do not erase Flash memory");
    session.memory.loadRaw(0, 0x20211000, helperBin, 32, false);
    equal(read(0x20211000, bytes(helperBin).length), bytes(helperBin), "parking code");
    var entry = session.symbol.getAddress("_park");
    if (entry < 0x20211000 || entry >= 0x20211000 + bytes(helperBin).length) {
        throw "Parking entry outside verified RAM code";
    }
    session.memory.writeRegister("PC", entry);
    if ((session.memory.readRegister("PC") & ~1) != (entry & ~1)) {
        throw "Parking PC verification failed; no reset attempted";
    }
    print("PARKED: no application execution; safe RAM loop if debugger detaches");
}
try {
    session.options.setBoolean("AutoResetOnConnect", false);
    session.options.setBoolean("HaltOnConnect", true);
    if (!session.options.getBoolean("KeepDebugPoweredAtDisconnect")) {
        throw "Debug power must remain enabled at disconnect";
    }
    session.options.setBoolean("RestartOnSymbolLoad", false);
    session.options.setBoolean("AutoRunToLabelOnRestart", false);
    session.options.setBoolean("AutoRunToLabelOnReset", false);
    session.options.setBoolean("FlashResetBeforeLoadSetting", false);
    session.options.setBoolean("FlashResetAfterLoadSetting", false);
    session.options.setBoolean("EnableWaitForDebug", false);
    session.options.setBoolean("FlashVerification", false);
    session.options.setString("VerifyAfterProgramLoad", "Full verification");
    session.options.setString("FlashEraseSelection", "Do not erase Flash memory");
    session.target.connect();
    if (String(arguments[0]) == "capture") {
        capture(output);
    } else if (String(arguments[0]) == "program") {
        var stage = Number(arguments[8]);
        var addresses = [0, 0x40000, 0x44000, 0x4000, 0x41d03800, 0x41c00000];
        if (!isFinite(stage) || stage % 1 || stage < 0 || stage > 5) { throw "Unknown stage"; }
        var payload = String(arguments[7]);
        var length = bytes(payload).length;
        if (length % 8 || length == 0 ||
            (stage < 2 && length > 0x4000) ||
            (stage >= 2 && stage < 4 && length > 0x3c000) ||
            (stage == 4 && length != 64) || (stage == 5 && length != 1024)) {
            throw "Payload outside stage scope";
        }
        capture(output + "/before", String(arguments[5]));
        compare(output + "/before", String(arguments[5]));
        guard();
        if (stage < 4) {
            session.options.setString("FlashEraseSelection", "Erase MAIN memory sectors by range (specify below)");
            session.options.setString("FlashEraseSectorsStartAddress", "0x" + addresses[stage].toString(16));
            session.options.setString("FlashEraseSectorsEndAddress", "0x" +
                (addresses[stage] + Math.ceil(length / 1024) * 1024 - 1).toString(16));
        } else if (stage == 5) {
            session.options.setString("FlashEraseSelection", "Erase MAIN and NONMAIN necessary sectors only (see warning above)");
        }
        session.memory.loadBinaryProgram(payload, addresses[stage]);
        // Auto-run is disabled; TI leaves its own programming algorithm halted.
        guard(true);
        equal(read(addresses[stage], length), bytes(payload), "programmed payload");
        session.options.setString("FlashEraseSelection", "Do not erase Flash memory");
        capture(output + "/after", String(arguments[6]));
        compare(output + "/after", String(arguments[6]));
        print("STAGE VERIFIED: " + stage);
    } else { throw "Unknown operation"; }
} finally {
    if (factoryValidated) { park(); }
    session.terminate();
    server.stop();
}
