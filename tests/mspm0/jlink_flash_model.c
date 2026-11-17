/* Executes the production host-side J-Link verifier against a flash model.
 * No target access. Blank reads deliberately return changing non-FF bytes.
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t U32;
typedef unsigned char U8;
static U8 memory[0x80000], blank_map[0x10000];
static U32 base, size, command, address, status, forced_status, elapsed;
static unsigned bad_commands, blank_reads, reads, glitch;
void model_init(U32 region_base, U32 region_size) {
    base = region_base; size = region_size; command = address = status = 0;
    forced_status = elapsed = bad_commands = blank_reads = reads = glitch = 0;
    memset(memory, 255, sizeof memory); memset(blank_map, 1, sizeof blank_map);
}
void model_word(U32 index, U32 lo, U32 hi, U32 blank) {
    memcpy(memory + index * 8, &lo, 4); memcpy(memory + index * 8 + 4, &hi, 4);
    blank_map[index] = blank;
}
void model_status(U32 value) { forced_status = value; }
void model_time(U32 value) { elapsed = value; }
void model_glitch(U32 value) { glitch = value; }
U32 model_bad_commands(void) { return bad_commands; }
U32 model_blank_reads(void) { return blank_reads; }
int JLINK_GetTime(void) { return elapsed; }
void JLINK_SYS_Report(const char *message) { (void)message; }
void JLINK_SYS_Report1(const char *message, U32 value) { (void)message; (void)value; }
void JLINK_MEM_WriteU32(U32 reg, U32 value) {
    if (reg == 0x400ce104) {
        if (value != 0 && value != 5 && value != 6) { bad_commands++; }
        command = value;
    } else if (reg == 0x400ce120) { address = value; }
    else if (reg == 0x400ce100 && value == 1) {
        if (command == 5) { status = 3; }
        else if (command == 6 && address >= base && address - base < size && !(address & 7)) {
            status = forced_status ? forced_status : blank_map[(address - base) / 8] ? 3 : 0x21;
        } else { bad_commands++; status = 0x41; }
    } else { bad_commands++; }
}
U32 JLINK_MEM_ReadU32(U32 reg) {
    U32 value;
    if (reg >= 0x41e00000 && reg < 0x41e04000) { reg -= 0x100000; }
    if (reg == 0x400ce3d0) { return status; }
    if (reg == 0x400ce108) { return 0; }
    if (reg >= base && reg - base <= size - 4) {
        reads++;
        if (blank_map[(reg - base) / 8]) {
            blank_reads++;
            return (reads & 1) ? 0xffffffff : 0x7fffffff;
        }
        memcpy(&value, memory + reg - base, 4);
        return glitch && (reads % 4 == 3) ? value ^ 1 : value;
    }
    return 0;
}
int JLINK_FILE_Read(const U8 *name, U8 *data, U32 offset, U32 length, U32 *crc) {
    FILE *file = fopen((const char *)name, "rb");
    (void)crc;
    if (!file) { return -1; }
    if (fseek(file, offset, SEEK_SET)) { fclose(file); return -1; }
    int count = fread(data, 1, length, file); fclose(file); return count;
}
int JLINK_FILE_Write(const U8 *name, U8 *data, U32 offset, U32 length) {
    FILE *file = fopen((const char *)name, "r+b");
    if (!file) { return -1; }
    if (fseek(file, offset, SEEK_SET)) { fclose(file); return -1; }
    int count = fwrite(data, 1, length, file); fclose(file); return count;
}
#include "flash_verify.JLinkScript"
