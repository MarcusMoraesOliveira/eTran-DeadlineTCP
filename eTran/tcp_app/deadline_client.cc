/**
 * DeadlineTCP test client.
 *
 * Opens one connection to epoll_server, sets deadline/size through
 * the DeadlineTCP API (before or after connect), then transfers total_bytes as
 * request/response rounds (or back to back with -S) and reports the completion
 * time against the deadline.
 */
#include <arpa/inet.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <unistd.h>
#include <errno.h>
#include <string.h>
#include <time.h>
#include <fcntl.h>
#include <netinet/tcp.h>

#include <fstream>
#include <sstream>

#include <algorithm>
#include <iostream>
#include <string>
#include <vector>

#include <deadline_tcp.h>

#define SHORT_RESPONSE_SIZE 100

std::string server_ip_str = "192.168.6.1";
uint16_t server_port = 50000;
unsigned int message_bytes = 100;
uint64_t total_bytes = 1000000;
uint64_t deadline_us = 10000;
bool set_before_connect = false;
/* write back to back without waiting for responses (backlogged sender) */
bool stream = false;
/* transfers to run, each on a new connection */
unsigned int repeats = 1;

/* -f: concurrent flows in this process, sharing the bottleneck. Separate
 * client processes work too: the micro_kernel needs one NIC queue per
 * application (-q >= number of applications, each with ETRAN_NR_NIC_QUEUES=1) */
struct flow_spec {
    uint64_t deadline_us;   /* 0 = no deadline/size */
};
std::vector<struct flow_spec> flows;

/* -w: workload file (Phase 7), one flow per line: start_us size_bytes deadline_us */
std::string workload_file;
/* -D: evaluate the workload deadlines but do not give them to the transport (baselines) */
bool no_set_deadline = false;
/* -C: Linux congestion control for the kernel TCP baselines (TCP_CONGESTION) */
std::string cc_name;
/* -W: with -w, bytes per write() call. 1000 B writes, one per flow per pass,
 * made the client loop the bottleneck with hundreds of active flows (RPC FCTs
 * of 30 ms for 12 KB): give the transport what it accepts, it decides */
size_t wl_chunk = 64000;

static inline uint64_t now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}

static int set_params(int fd, uint64_t deadline_us)
{
    if (deadline_tcp_set_deadline(fd, deadline_us)) {
        fprintf(stderr, "deadline_tcp_set_deadline: %s\n", strerror(errno));
        return -1;
    }
    if (deadline_tcp_set_size(fd, total_bytes)) {
        fprintf(stderr, "deadline_tcp_set_size: %s\n", strerror(errno));
        return -1;
    }
    printf("set deadline_us %lu total_bytes %lu (%s connect)\n",
           deadline_us, total_bytes, set_before_connect ? "before" : "after");
    return 0;
}

static int xfer(int fd, char *buf, size_t len, bool is_write)
{
    size_t done = 0;
    while (done < len) {
        ssize_t ret = is_write ? write(fd, buf + done, len - done) : read(fd, buf + done, len - done);
        if (ret <= 0) {
            fprintf(stderr, "%s failed: %s\n", is_write ? "write" : "read", strerror(errno));
            return -1;
        }
        done += ret;
    }
    return 0;
}

int parse_args(int argc, char *argv[])
{
    int opt;
    while ((opt = getopt(argc, argv, "i:p:b:n:d:BSr:f:w:DC:W:")) != -1) {
        switch (opt) {
            case 'i':
                server_ip_str = optarg;
                break;
            case 'p':
                server_port = std::stoi(optarg);
                break;
            case 'b':
                message_bytes = std::stoi(optarg);
                break;
            case 'n':
                total_bytes = std::stoull(optarg);
                break;
            case 'd':
                deadline_us = std::stoull(optarg);
                break;
            case 'B':
                set_before_connect = true;
                break;
            case 'S':
                stream = true;
                break;
            case 'r':
                repeats = std::stoul(optarg);
                break;
            case 'f': {
                /* deadline_us[,deadline_us...] */
                std::string spec = optarg;
                size_t pos = 0;
                while (pos <= spec.size()) {
                    size_t end = spec.find(',', pos);
                    if (end == std::string::npos)
                        end = spec.size();
                    struct flow_spec fs;
                    fs.deadline_us = std::stoull(spec.substr(pos, end - pos));
                    flows.push_back(fs);
                    pos = end + 1;
                }
                break;
            }
            case 'w':
                workload_file = optarg;
                break;
            case 'D':
                no_set_deadline = true;
                break;
            case 'C':
                cc_name = optarg;
                break;
            case 'W':
                wl_chunk = std::stoul(optarg);
                break;
            default:
                std::cout << "Usage: " << argv[0] <<
                    " [-i server_ip, default:192.168.6.1]" <<
                    " [-p server_port, default:50000]" <<
                    " [-b request bytes, must match server -b, default:100]" <<
                    " [-n total bytes, default:1000000]" <<
                    " [-d deadline us, 0 = do not set deadline/size (baseline), default:10000]" <<
                    " [-B set parameters before connect()]" <<
                    " [-S stream: send back to back, do not wait for responses]" <<
                    " [-r repeat the transfer on new connections, default:1]" <<
                    " [-f concurrent flows of -n bytes each, deadline_us[,...] (0 = no deadline), implies -S, e.g. 25000,40000]" <<
                    " [-w workload file: start_us size_bytes deadline_us per line]" <<
                    " [-D with -w: do not set deadlines, only evaluate them]" <<
                    " [-C Linux congestion control (kernel TCP baselines)]" << std::endl;
                return -1;
        }
    }
    return 0;
}

struct run_result {
    uint64_t xfer_us;       /* first write until the last byte is delivered */
    uint64_t dl_us;         /* from setting the deadline until the last byte is delivered */
    uint64_t connect_us;
};

/* one connection: connect, (set parameters), transfer total_bytes */
static int run_once(struct run_result *r)
{
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        perror("socket");
        return -1;
    }

    bool use_deadline = deadline_us != 0;
    uint64_t start_us = now_us(), dl_start_us = 0;

    if (use_deadline && set_before_connect) {
        dl_start_us = now_us();
        if (set_params(fd, deadline_us))
            return -1;
    }

    struct sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(server_port);
    addr.sin_addr.s_addr = inet_addr(server_ip_str.c_str());
    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr))) {
        perror("connect");
        return -1;
    }

    if (use_deadline && !set_before_connect) {
        dl_start_us = now_us();
        if (set_params(fd, deadline_us))
            return -1;
    }

    uint64_t xfer_start_us = now_us();
    char *buf = (char *)calloc(1, std::max(message_bytes, (unsigned int)SHORT_RESPONSE_SIZE));
    uint64_t sent = 0;
    if (stream) {
        /* non-blocking: send whatever fits, then drain responses so the
         * receive window never closes */
        if (fcntl(fd, F_SETFL, fcntl(fd, F_GETFL, 0) | O_NONBLOCK)) {
            fprintf(stderr, "fcntl O_NONBLOCK failed\n");
            return -1;
        }
        /* the server answers every message_bytes it receives: the last answer
         * means the last byte was delivered */
        uint64_t expect_resp = total_bytes % message_bytes == 0 ?
                               total_bytes / message_bytes * SHORT_RESPONSE_SIZE : 0;
        uint64_t resp = 0;
        char rbuf[65536];
        ssize_t ret;
        while (sent < total_bytes || resp < expect_resp) {
            if (sent < total_bytes) {
                ret = write(fd, buf, std::min((uint64_t)message_bytes, total_bytes - sent));
                if (ret < 0) {
                    fprintf(stderr, "write failed: %s\n", strerror(errno));
                    return -1;
                }
                sent += ret;
            }
            while ((ret = read(fd, rbuf, sizeof(rbuf))) > 0)
                resp += ret;
            if (ret < 0) {
                fprintf(stderr, "read failed: %s\n", strerror(errno));
                return -1;
            }
        }
    } else {
        while (sent < total_bytes) {
            if (xfer(fd, buf, message_bytes, true) || xfer(fd, buf, SHORT_RESPONSE_SIZE, false))
                return -1;
            sent += message_bytes;
        }
    }

    uint64_t end_us = now_us();
    r->xfer_us = end_us - xfer_start_us;
    r->connect_us = xfer_start_us - start_us;
    r->dl_us = use_deadline ? end_us - dl_start_us : 0;

    if (use_deadline)
        printf("sent %lu bytes in %lu us (deadline %lu us: %s, slack %ld us), transfer %lu us, goodput %.1f Mbps\n",
               sent, r->dl_us, deadline_us, r->dl_us <= deadline_us ? "MET" : "MISSED",
               (int64_t)deadline_us - (int64_t)r->dl_us, r->xfer_us, sent * 8.0 / r->xfer_us);
    else
        printf("sent %lu bytes (no deadline), transfer %lu us, goodput %.1f Mbps\n",
               sent, r->xfer_us, sent * 8.0 / r->xfer_us);

    free(buf);
    close(fd);
    return 0;
}

struct flow_run {
    int fd;
    uint64_t sent;
    uint64_t resp;
    uint64_t end_us;
};

/**
 * -f: connect all flows first, then set their parameters and start them
 * together, so they compete for the bottleneck. Writes are round robin, one
 * message per flow per pass: the application offers the same load to every
 * flow and the transport decides who gets the bandwidth.
 * fct[i] / met[i] collect the completion time / deadlines met of flow i.
 */
static int run_concurrent(std::vector<std::vector<uint64_t>> &fct, std::vector<unsigned int> &met)
{
    std::vector<struct flow_run> runs(flows.size());

    struct sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(server_port);
    addr.sin_addr.s_addr = inet_addr(server_ip_str.c_str());

    for (auto &r : runs) {
        r = {};
        r.fd = socket(AF_INET, SOCK_STREAM, 0);
        if (r.fd < 0) {
            perror("socket");
            return -1;
        }
        if (connect(r.fd, (struct sockaddr *)&addr, sizeof(addr))) {
            perror("connect");
            return -1;
        }
        if (fcntl(r.fd, F_SETFL, fcntl(r.fd, F_GETFL, 0) | O_NONBLOCK)) {
            fprintf(stderr, "fcntl O_NONBLOCK failed\n");
            return -1;
        }
    }

    uint64_t start_us = now_us();
    for (size_t i = 0; i < flows.size(); i++) {
        if (flows[i].deadline_us && set_params(runs[i].fd, flows[i].deadline_us))
            return -1;
    }

    /* the server answers every message_bytes it receives: the last answer
     * means the last byte was delivered */
    uint64_t expect_resp = total_bytes / message_bytes * SHORT_RESPONSE_SIZE;
    char *buf = (char *)calloc(1, message_bytes);
    char rbuf[65536];
    size_t active = runs.size();
    while (active) {
        for (auto &r : runs) {
            if (r.end_us)
                continue;
            ssize_t ret;
            if (r.sent < total_bytes) {
                ret = write(r.fd, buf, std::min((uint64_t)message_bytes, total_bytes - r.sent));
                if (ret < 0 && errno != EAGAIN) {
                    fprintf(stderr, "write failed: %s\n", strerror(errno));
                    return -1;
                }
                if (ret > 0)
                    r.sent += ret;
            }
            while ((ret = read(r.fd, rbuf, sizeof(rbuf))) > 0)
                r.resp += ret;
            if (ret < 0 && errno != EAGAIN) {
                fprintf(stderr, "read failed: %s\n", strerror(errno));
                return -1;
            }
            if (r.sent >= total_bytes && r.resp >= expect_resp) {
                r.end_us = now_us();
                active--;
            }
        }
    }

    for (size_t i = 0; i < runs.size(); i++) {
        uint64_t us = runs[i].end_us - start_us;
        fct[i].push_back(us);
        if (flows[i].deadline_us) {
            met[i] += us <= flows[i].deadline_us;
            printf("flow %zu (deadline %lu us): %lu bytes in %lu us, %s (slack %ld us), goodput %.1f Mbps\n",
                   i, flows[i].deadline_us, runs[i].sent, us,
                   us <= flows[i].deadline_us ? "MET" : "MISSED", (int64_t)flows[i].deadline_us - (int64_t)us,
                   runs[i].sent * 8.0 / us);
        } else {
            printf("flow %zu (no deadline): %lu bytes in %lu us, goodput %.1f Mbps\n",
                   i, runs[i].sent, us, runs[i].sent * 8.0 / us);
        }
    }

    free(buf);
    for (auto &r : runs)
        close(r.fd);
    return 0;
}


struct wl_flow {
    uint64_t start_us, size, deadline_us;
    int fd;
    bool started;
    uint64_t sent, resp, begin_us, end_us;
};

/**
 * -w: open-loop workload. All connections are opened first, then flow i starts
 * start_us after time zero: its deadline/size are set at that moment (unless -D)
 * and it is written round robin with the other active flows, one message per
 * flow per pass. The server answers every message_bytes: the last answer means
 * the last byte was delivered. Prints one FLOW line per flow.
 */
static int run_workload(void)
{
    std::vector<struct wl_flow> wf;
    std::ifstream in(workload_file);
    std::string line;
    while (std::getline(in, line)) {
        if (line.empty() || line[0] == '#')
            continue;
        std::istringstream ls(line);
        struct wl_flow f = {};
        if (!(ls >> f.start_us >> f.size >> f.deadline_us) || !f.size || f.size % message_bytes) {
            fprintf(stderr, "bad workload line (size must be a multiple of -b): %s\n", line.c_str());
            return -1;
        }
        if (!wf.empty() && f.start_us < wf.back().start_us) {
            fprintf(stderr, "workload must be sorted by start_us: %s\n", line.c_str());
            return -1;
        }
        wf.push_back(f);
    }
    if (wf.empty()) {
        fprintf(stderr, "empty workload %s\n", workload_file.c_str());
        return -1;
    }

    struct sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(server_port);
    addr.sin_addr.s_addr = inet_addr(server_ip_str.c_str());
    for (auto &f : wf) {
        f.fd = socket(AF_INET, SOCK_STREAM, 0);
        if (f.fd < 0) {
            perror("socket");
            return -1;
        }
        if (!cc_name.empty() && setsockopt(f.fd, IPPROTO_TCP, TCP_CONGESTION, cc_name.c_str(), cc_name.size())) {
            perror("setsockopt TCP_CONGESTION");
            return -1;
        }
        if (connect(f.fd, (struct sockaddr *)&addr, sizeof(addr))) {
            perror("connect");
            return -1;
        }
        if (fcntl(f.fd, F_SETFL, fcntl(f.fd, F_GETFL, 0) | O_NONBLOCK)) {
            fprintf(stderr, "fcntl O_NONBLOCK failed\n");
            return -1;
        }
    }
    /* flow -> local port, to match per-connection stats (ss) to flows */
    for (size_t i = 0; i < wf.size(); i++) {
        struct sockaddr_in la = {};
        socklen_t ll = sizeof(la);
        if (!getsockname(wf[i].fd, (struct sockaddr *)&la, &ll))
            printf("CONN %zu lport %u\n", i, ntohs(la.sin_port));
    }
    printf("connected %zu flows\n", wf.size());

    char *buf = (char *)calloc(1, wl_chunk);
    char rbuf[65536];
    size_t next = 0, done = 0;
    std::vector<size_t> active;
    uint64_t t0 = now_us();
    while (done < wf.size()) {
        uint64_t now = now_us() - t0;
        /* flows are sorted by start time (checked when loading) */
        for (; next < wf.size() && wf[next].start_us <= now; next++) {
            size_t i = next;
            auto &f = wf[i];
            f.started = true;
            f.begin_us = now_us();
            if (f.deadline_us && !no_set_deadline) {
                if (deadline_tcp_set_deadline(f.fd, f.deadline_us) || deadline_tcp_set_size(f.fd, f.size)) {
                    fprintf(stderr, "deadline_tcp_set_*: %s\n", strerror(errno));
                    return -1;
                }
            }
            active.push_back(i);
        }
        for (size_t k = 0; k < active.size();) {
            auto &f = wf[active[k]];
            ssize_t ret;
            if (f.sent < f.size) {
                ret = write(f.fd, buf, std::min((uint64_t)wl_chunk, f.size - f.sent));
                if (ret < 0 && errno != EAGAIN) {
                    fprintf(stderr, "write failed: %s\n", strerror(errno));
                    return -1;
                }
                if (ret > 0)
                    f.sent += ret;
            }
            while ((ret = read(f.fd, rbuf, sizeof(rbuf))) > 0)
                f.resp += ret;
            if (ret < 0 && errno != EAGAIN) {
                fprintf(stderr, "read failed: %s\n", strerror(errno));
                return -1;
            }
            if (f.sent >= f.size && f.resp >= f.size / message_bytes * SHORT_RESPONSE_SIZE) {
                f.end_us = now_us();
                done++;
                active[k] = active.back();
                active.pop_back();
                continue;
            }
            k++;
        }
    }
    uint64_t total_us = now_us() - t0;

    uint64_t bytes = 0;
    unsigned int with_dl = 0, met = 0;
    for (size_t i = 0; i < wf.size(); i++) {
        auto &f = wf[i];
        uint64_t fct = f.end_us - f.begin_us;
        bytes += f.size;
        bool m = f.deadline_us && fct <= f.deadline_us;
        with_dl += f.deadline_us != 0;
        met += m;
        printf("FLOW %zu start_us %lu size %lu deadline_us %lu fct_us %lu met %d\n",
               i, f.start_us, f.size, f.deadline_us, fct, f.deadline_us ? (int)m : -1);
        close(f.fd);
    }
    printf("WORKLOAD flows %zu bytes %lu duration_us %lu goodput_Mbps %.1f deadlines_met %u/%u\n",
           wf.size(), bytes, total_us, bytes * 8.0 / total_us, met, with_dl);
    free(buf);
    return 0;
}

static uint64_t percentile(std::vector<uint64_t> v, double p)
{
    std::sort(v.begin(), v.end());
    return v[std::min(v.size() - 1, (size_t)(p / 100 * v.size()))];
}

int main(int argc, char *argv[])
{
    if (parse_args(argc, argv))
        return -1;
    /* line buffered even through a pipe (tee): a run that hangs or crashes keeps its output */
    setvbuf(stdout, NULL, _IOLBF, 0);

    if (!workload_file.empty())
        return run_workload() ? -1 : 0;

    if (!flows.empty()) {
        if (total_bytes % message_bytes) {
            fprintf(stderr, "-f needs -n to be a multiple of -b\n");
            return -1;
        }
        std::vector<std::vector<uint64_t>> fct(flows.size());
        std::vector<unsigned int> met(flows.size());
        for (unsigned int i = 0; i < repeats; i++) {
            if (run_concurrent(fct, met))
                return -1;
        }
        for (size_t i = 0; i < flows.size(); i++) {
            double mean = 0;
            for (auto x : fct[i]) mean += x;
            mean /= fct[i].size();
            printf("SUMMARY flow %zu deadline_us %lu | runs %u | fct_us mean %.0f p50 %lu max %lu | goodput_mean_Mbps %.1f",
                   i, flows[i].deadline_us, repeats, mean, percentile(fct[i], 50),
                   percentile(fct[i], 100), total_bytes * 8.0 / mean);
            if (flows[i].deadline_us)
                printf(" | met %u/%u", met[i], repeats);
            printf("\n");
        }
        return 0;
    }
    if (stream && total_bytes % message_bytes)
        fprintf(stderr, "warning: -n is not a multiple of -b, completion is measured at the last write\n");

    std::vector<uint64_t> xfer, dl;
    unsigned int met = 0;
    for (unsigned int i = 0; i < repeats; i++) {
        struct run_result r;
        if (run_once(&r))
            return -1;
        xfer.push_back(r.xfer_us);
        if (deadline_us) {
            dl.push_back(r.dl_us);
            met += r.dl_us <= deadline_us;
        }
    }

    if (repeats > 1) {
        double mean = 0;
        for (auto x : xfer) mean += x;
        mean /= xfer.size();
        printf("SUMMARY runs %u bytes %lu deadline_us %lu | transfer_us mean %.0f p50 %lu p99 %lu max %lu | goodput_mean_Mbps %.1f",
               repeats, total_bytes, deadline_us, mean, percentile(xfer, 50), percentile(xfer, 99),
               percentile(xfer, 100), total_bytes * 8.0 / mean);
        if (deadline_us)
            printf(" | met %u/%u (miss ratio %.2f)", met, repeats, 1.0 - (double)met / repeats);
        printf("\n");
    }
    return 0;
}
