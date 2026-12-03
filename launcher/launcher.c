/* Minimal GUI-subsystem Windows host. No C runtime dependency. */
typedef unsigned short Wide;
typedef unsigned long long Handle;
typedef unsigned int Dword;
typedef int Bool;
#define API __attribute__((ms_abi))

typedef struct {
    Dword size;
    Wide *reserved, *desktop, *title;
    Dword x, y, width, height, columns, rows, fill, flags;
    Wide show, reserved_size;
    unsigned char *reserved_data;
    Handle input, output, error;
} StartupInfo;

typedef struct {
    Handle process, thread;
    Dword process_id, thread_id;
} ProcessInformation;

#pragma GCC visibility push(hidden)
extern API Dword (*GetTempPathW)(Dword, Wide *);
extern API Dword (*GetTempFileNameW)(const Wide *, const Wide *, Dword, Wide *);
extern API Handle (*CreateFileW)(const Wide *, Dword, Dword, void *, Dword, Dword, Handle);
extern API Bool (*WriteFile)(Handle, const void *, Dword, Dword *, void *);
extern API Bool (*CloseHandle)(Handle);
extern API Bool (*DeleteFileW)(const Wide *);
extern API Dword (*GetModuleFileNameW)(Handle, Wide *, Dword);
extern API Dword (*GetSystemDirectoryW)(Wide *, Dword);
extern API Bool (*SetEnvironmentVariableW)(const Wide *, const Wide *);
extern API Bool (*CreateProcessW)(const Wide *, Wide *, void *, void *, Bool, Dword, void *,
                               const Wide *, StartupInfo *, ProcessInformation *);
extern API Dword (*WaitForSingleObject)(Handle, Dword);
extern API Bool (*GetExitCodeProcess)(Handle, Dword *);
extern API void (*ExitProcess)(Dword);
extern API int (*MessageBoxW)(Handle, const Wide *, const Wide *, Dword);

extern const unsigned char wizard_start[], wizard_end[];
#pragma GCC visibility pop
static Wide temp_directory[261], temp_script[261], executable[32768], powershell[32768];
static StartupInfo startup;
static ProcessInformation process;
static Wide command[] =
    L"powershell.exe -NoLogo -NoProfile -NonInteractive -STA -Command "
    L"\"& ([ScriptBlock]::Create([IO.File]::ReadAllText($env:GAME_TRANSLATOR_BOOTSTRAP_SCRIPT)))\"";

API void launcher_entry(void) {
    const Wide *error = L"Не удалось запустить мастер Game Translator.";
    Dword code = 1;
    Dword path_length = GetModuleFileNameW(0, executable, 32768);
    if (!path_length || path_length >= 32768) goto finish;
    Dword directory_length = GetSystemDirectoryW(powershell, 32768);
    const Wide suffix[] = L"\\WindowsPowerShell\\v1.0\\powershell.exe";
    if (!directory_length || directory_length + sizeof(suffix) / sizeof(Wide) > 32768) goto finish;
    for (Dword i = 0; i < sizeof(suffix) / sizeof(Wide); i++)
        powershell[directory_length + i] = suffix[i];

    Dword temporary_length = GetTempPathW(261, temp_directory);
    if (!temporary_length || temporary_length >= 261 ||
        !GetTempFileNameW(temp_directory, L"gtr", 0, temp_script)) goto finish;

    Handle script = CreateFileW(temp_script, 0x40000000, 0, 0, 5, 0x100, 0);
    if (script == (Handle)-1) goto cleanup;
    Dword bytes_written = 0;
    Dword size = (Dword)(wizard_end - wizard_start);
    Bool written = WriteFile(script, wizard_start, size, &bytes_written, 0);
    CloseHandle(script);
    if (!written || bytes_written != size ||
        !SetEnvironmentVariableW(L"GAME_TRANSLATOR_BOOTSTRAP_SCRIPT", temp_script) ||
        !SetEnvironmentVariableW(L"GAME_TRANSLATOR_LAUNCH_EXE", executable)) goto cleanup;

    startup.size = sizeof(startup);
    if (!CreateProcessW(powershell, command, 0, 0, 0, 0x08000000, 0, temp_directory, &startup, &process)) {
        error = L"Windows PowerShell не запустился. Откройте приложение внутри Windows 11.";
        goto cleanup;
    }
    CloseHandle(process.thread);
    if (WaitForSingleObject(process.process, 0xffffffff) == 0 &&
        GetExitCodeProcess(process.process, &code) && code == 0) error = 0;
    CloseHandle(process.process);

cleanup:
    DeleteFileW(temp_script);
finish:
    if (error) MessageBoxW(0, error, L"Game Translator", 0x10);
    ExitProcess(code);
}
