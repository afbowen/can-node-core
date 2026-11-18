"""Execute the generated factory and CSC guards against reset/security states."""
import ctypes as C
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from paths import BUILD, ROOT
import sys
sys.path.insert(0, str(ROOT / 'tools'))
import commission as c

MODEL = r'''
#include <stdint.h>
typedef uint32_t U32;
typedef unsigned char U8;
U32 State, PC, Halt, MainProtection, DataProtection, Policy;
int BeforeResult, AfterResult, BeforeCalls, AfterCalls, Pulses, BadWrites;
static U32 selected_ap, staged;
int CheckBefore(void) { BeforeCalls++; return BeforeResult; }
int CheckAfter(void) { AfterCalls++; return AfterResult; }
int JLINK_SkipInitECCRAMOnConnect;
U32 JLINK_MEM_ReadU32(U32 address) {
    switch (address) {
    case 0x400b2048: return State;
    case 0xe000edf0: return Halt;
    case 0xe000edf8: return PC;
    case 0x400b2000: return MainProtection;
    case 0x400b2014: return DataProtection;
    case 0x41c00018: return Policy;
    case 0x41c00014: return 0xaabbaabb;
    case 0: return 0x2020ff00;
    case 0xe000edfc: return 1;
    default: return 0;
    }
}
void JLINK_MEM_WriteU32(U32 address, U32 value) {
    if (address != 0xe000edf0 && address != 0xe000edf4 && address != 0xe000edfc) { BadWrites++; }
    (void)value;
}
void JLINK_CORESIGHT_WriteDP(int index, U32 value) { (void)index; selected_ap = value; }
U32 JLINK_CORESIGHT_ReadAP(int index) {
    if (selected_ap == 0x020000f0 && index == 3) { return 0x002e0000; }
    if (selected_ap == 0x02000000) {
        if (index == 1) { return staged ? 0x207 : 0; }
        if (index == 2) { return 0x10003; }
        if (index == 3) { return 6; }
    }
    return 0x20000;
}
void JLINK_CORESIGHT_WriteAP(int index, U32 value) {
    if (selected_ap == 0x02000000 && index == 1) {
        if (value != 0x206) { BadWrites++; }
        staged = 1;
    }
}
void JLINK_TIF_ActivateTargetReset(void) { Pulses++; }
void JLINK_TIF_ReleaseTargetReset(void) {}
void JLINK_SYS_Sleep(int value) { (void)value; }
void JLINK_SYS_Report(const char *value) { (void)value; }
void JLINK_SYS_Report1(const char *message, U32 value) { (void)message; (void)value; }
'''


class JLinkGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.libraries = {}
        boot = (BUILD / 'boot.bin').read_bytes()
        for name in ('factory-blank', 'factory-installed', 'csc-repair', 'factory-readonly'):
            with patch.object(c, 'verification_script', return_value=''):
                if name == 'csc-repair':
                    script = c.programming_guard(False, boot, Path('before'), Path('after'))
                    clear = 'ResetCount = 0;'
                else:
                    refs = () if name == 'factory-readonly' else (Path('before'), Path('after'))
                    script = c.factory_guard(name != 'factory-installed', boot, *refs)
                    clear = 'FactoryResetCount = FactoryProgramCount = 0;'
            source = Path(cls.work.name) / (name + '.c')
            binary = source.with_suffix('.so')
            source.write_text(MODEL + script + '''
void model_init(U32 pc, U32 state, U32 policy) {
    PC = pc; State = state; Policy = policy; Halt = 0x30003;
    MainProtection = DataProtection = 0;
    BeforeResult = AfterResult = BeforeCalls = AfterCalls = Pulses = BadWrites = 0;
    selected_ap = staged = 0;
''' + clear + '\n}\n')
            subprocess.run(['gcc', '-std=c99', '-Wall', '-Wextra', '-Werror', '-shared',
                            '-fPIC', str(source), '-o', str(binary)], check=True, capture_output=True)
            lib = C.CDLL(str(binary))
            lib.model_init.argtypes = [C.c_uint32] * 3
            cls.libraries[name] = lib

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def setup_guard(self, name, state=None):
        lib = self.libraries[name]
        lib.model_init(0x01000004 if name in ('factory-blank', 'factory-readonly') else 0x170c,
                       (4 if name == 'csc-repair' else 1) if state is None else state,
                       0xffffffff if name == 'csc-repair' else 0xaabbaabb)
        return lib

    def test_factory_and_csc_states_are_not_interchangeable(self):
        for name, valid in (('factory-blank', 1), ('factory-installed', 1), ('csc-repair', 4)):
            for state in (0, 1, 4, 5, 0x405, 0x1405):
                with self.subTest(name=name, state=state):
                    lib = self.setup_guard(name, state)
                    if state == valid:
                        self.assertEqual(lib.ResetTarget(), 0)
                        self.assertEqual(lib.AfterResetTarget(), 0)
                        self.assertEqual(lib.HandleBeforeFlashProg(), 0)
                        self.assertEqual(lib.HandleAfterFlashProg(), 0)
                    else:
                        self.assertLess(lib.ResetTarget(), 0)
                        self.assertLess(lib.HandleBeforeFlashProg(), 0)
                    self.assertEqual(C.c_int.in_dll(lib, 'BadWrites').value, 0)

    def test_factory_rejects_execution_mapping_permissions_and_changed_policy(self):
        for name in ('factory-blank', 'factory-installed'):
            for field, value in [('PC', 0x20200100), ('PC', 0xfffffffe), ('Halt', 0x10001),
                                  ('State', 0x1001), ('MainProtection', 1),
                                  ('DataProtection', 1), ('Policy', 0xffffffff)]:
                with self.subTest(name=name, field=field):
                    lib = self.setup_guard(name)
                    self.assertEqual(lib.ResetTarget(), 0)
                    C.c_uint32.in_dll(lib, field).value = value
                    self.assertLess(lib.HandleBeforeFlashProg(), 0)
                    self.assertEqual(C.c_int.in_dll(lib, 'BeforeCalls').value, 0)

    def test_factory_allows_only_one_reset_and_one_verified_download(self):
        lib = self.setup_guard('factory-blank')
        self.assertEqual(lib.ResetTarget(), 0)
        self.assertEqual(lib.HandleBeforeFlashProg(), 0)
        self.assertLess(lib.HandleBeforeFlashProg(), 0)
        self.assertLess(lib.ResetTarget(), 0)
        self.assertEqual(C.c_int.in_dll(lib, 'Pulses').value, 1)
        self.assertEqual(C.c_int.in_dll(lib, 'BeforeCalls').value, 1)

    def test_nonmain_cannot_enable_csc_before_full_preimage_verification(self):
        lib = self.setup_guard('factory-installed')
        self.assertEqual(lib.ResetTarget(), 0)
        C.c_int.in_dll(lib, 'BeforeResult').value = -1
        self.assertLess(lib.HandleBeforeFlashProg(), 0)
        self.assertEqual(C.c_int.in_dll(lib, 'FactoryProgramCount').value, 0)
        self.assertLess(lib.HandleAfterFlashProg(), 0)

    def test_nonmain_write_keeps_latched_factory_state_until_next_bootrst(self):
        lib = self.setup_guard('factory-installed')
        self.assertEqual(lib.ResetTarget(), 0)
        self.assertEqual(lib.HandleBeforeFlashProg(), 0)
        C.c_uint32.in_dll(lib, 'Policy').value = 0xffffffff
        self.assertEqual(lib.HandleAfterFlashProg(), 0)
        C.c_uint32.in_dll(lib, 'State').value = 4
        self.assertLess(lib.HandleAfterFlashProg(), 0)
        self.assertEqual(C.c_int.in_dll(lib, 'AfterCalls').value, 1)

    def test_readonly_qualification_never_permits_programming(self):
        lib = self.setup_guard('factory-readonly')
        self.assertEqual(lib.ResetTarget(), 0)
        self.assertEqual(lib.AfterResetTarget(), 0)
        self.assertLess(lib.HandleBeforeFlashProg(), 0)
        self.assertLess(lib.HandleAfterFlashProg(), 0)
