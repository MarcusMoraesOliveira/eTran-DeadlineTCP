/*
 * Phase 8: per-program run count / run time (kernel.bpf_stats_enabled=1) as JSON,
 * in the shape of "bpftool -j prog show" (id, name, type, run_cnt, run_time_ns).
 * Replaces bpftool there: bpftool -j prog show also walks every process's file
 * descriptors with a BPF iterator to report pids, and runs with it in between
 * made every second eTran run on the same micro_kernel crash.
 * Build: gcc -O2 -o bpf_prog_stats bpf_prog_stats.c
 */
#include <linux/bpf.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

static long bpf(int cmd, union bpf_attr *attr)
{
    return syscall(__NR_bpf, cmd, attr, sizeof(*attr));
}

int main(void)
{
    union bpf_attr attr;
    unsigned int id = 0;
    int first = 1;
    printf("[");
    for (;;) {
        memset(&attr, 0, sizeof(attr));
        attr.start_id = id;
        if (bpf(BPF_PROG_GET_NEXT_ID, &attr))
            break;
        id = attr.next_id;
        memset(&attr, 0, sizeof(attr));
        attr.prog_id = id;
        int fd = bpf(BPF_PROG_GET_FD_BY_ID, &attr);
        if (fd < 0)
            continue;
        struct bpf_prog_info info;
        memset(&info, 0, sizeof(info));
        memset(&attr, 0, sizeof(attr));
        attr.info.bpf_fd = fd;
        attr.info.info_len = sizeof(info);
        attr.info.info = (unsigned long)&info;
        if (!bpf(BPF_OBJ_GET_INFO_BY_FD, &attr)) {
            printf("%s{\"id\": %u, \"name\": \"%.*s\", \"type\": %u, \"run_cnt\": %llu, \"run_time_ns\": %llu}",
                   first ? "" : ", ", info.id, (int)sizeof(info.name), info.name, info.type,
                   (unsigned long long)info.run_cnt, (unsigned long long)info.run_time_ns);
            first = 0;
        }
        close(fd);
    }
    printf("]\n");
    return 0;
}
