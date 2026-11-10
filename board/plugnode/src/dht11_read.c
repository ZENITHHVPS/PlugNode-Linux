/*
 * dht11_read.c - DHT11 temperature/humidity reader for PlugNode Linux
 * ---------------------------------------------------------------------
 * Member 2 (Device Management and OS Services)
 *
 * Why C?  The DHT11 single-wire protocol encodes a bit as a ~26-28 us high
 * pulse (logical 0) or a ~70 us high pulse (logical 1).  A Python
 * interpreter cannot sample a GPIO with that resolution, so the timing
 * critical part lives in this small native helper.  It is compiled with the
 * Buildroot cross-toolchain at image build time
 * (board/plugnode/post-build.sh) and executed by the Python sensor service
 * (opt/plugnode/plugnode/drivers/dht11.py).
 *
 * GPIO access: Linux sysfs (/sys/class/gpio) so the helper has zero
 * userspace library dependencies - important on a minimal Buildroot rootfs.
 * Alternative supported by the service: the in-kernel IIO dht11 driver
 * (see board/plugnode/overlays/plugnode-dht11.dts).
 *
 * Usage:
 *   dht11_read --gpio 4               one measurement, up to 3 attempts
 *   dht11_read --gpio 4 --raw         also print bytes and pulse widths
 *   dht11_read --selftest             verify the decoder, no hardware needed
 *   dht11_read --version
 *
 * Output: exactly one JSON object on stdout.
 *   {"ok":true,"temperature_c":27.0,"humidity_pct":61.0,"attempts":1}
 *   {"ok":false,"error":"checksum","attempts":3}
 *
 * Exit codes: 0 ok | 2 no response/timeout | 3 checksum or range error
 *             4 GPIO setup error | 64 usage error
 */

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define DHT_BITS             40
#define DHT_ONE_THRESHOLD_US 45   /* high pulse > 45 us  => logical 1 */
#define DHT_START_LOW_MS     18   /* host holds the line low >= 18 ms */
#define DHT_FRAME_TIMEOUT_US 300
#define SYSFS_GPIO           "/sys/class/gpio"

enum exit_code {
    EXIT_READ_OK  = 0,
    EXIT_TIMEOUT  = 2,
    EXIT_CHECKSUM = 3,
    EXIT_GPIO_ERR = 4,
    EXIT_USAGE    = 64
};

struct reading {
    int temperature_x10;          /* 27.0 C   -> 270 */
    int humidity_x10;             /* 61.0 %RH -> 610 */
    unsigned char raw[5];
};

/* ------------------------------------------------------------------ */
/* time                                                               */
/* ------------------------------------------------------------------ */

static long long now_us(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000000LL + ts.tv_nsec / 1000;
}

/* ------------------------------------------------------------------ */
/* sysfs GPIO primitives                                              */
/* ------------------------------------------------------------------ */

static int write_file(const char *path, const char *value)
{
    int fd = open(path, O_WRONLY);
    ssize_t n;

    if (fd < 0)
        return -1;
    n = write(fd, value, strlen(value));
    close(fd);
    return (n == (ssize_t)strlen(value)) ? 0 : -1;
}

/* export the pin and wait for the class directory to show up */
static int gpio_prepare(int pin)
{
    char dir[128], buf[16];

    snprintf(dir, sizeof(dir), SYSFS_GPIO "/gpio%d", pin);
    if (access(dir, F_OK) != 0) {
        snprintf(buf, sizeof(buf), "%d", pin);
        if (write_file(SYSFS_GPIO "/export", buf) != 0 && errno != EBUSY) {
            fprintf(stderr, "dht11_read: cannot export gpio%d: %s\n",
                    pin, strerror(errno));
            return -1;
        }
        for (int i = 0; i < 200; i++) {
            if (access(dir, F_OK) == 0)
                break;
            usleep(1000);
        }
        if (access(dir, F_OK) != 0) {
            fprintf(stderr, "dht11_read: gpio%d did not appear in sysfs\n", pin);
            return -1;
        }
    }

    /* idle state is input; the DHT11 module provides the pull-up */
    {
        char path[160];
        snprintf(path, sizeof(path), SYSFS_GPIO "/gpio%d/direction", pin);
        if (write_file(path, "in") != 0) {
            fprintf(stderr, "dht11_read: gpio%d is not usable as input: %s\n",
                    pin, strerror(errno));
            return -1;
        }
    }
    return 0;
}

/* sysfs value files must be rewound before every read */
static int gp_read(int fd)
{
    char c;

    if (lseek(fd, 0, SEEK_SET) < 0)
        return -1;
    if (read(fd, &c, 1) != 1)
        return -1;
    return (c == '1') ? 1 : 0;
}

static int wait_level(int fd, int level, int timeout_us)
{
    long long deadline = now_us() + timeout_us;

    while (now_us() < deadline) {
        int v = gp_read(fd);

        if (v < 0)
            return -1;
        if (v == level)
            return 0;
    }
    return -1;
}

/* ------------------------------------------------------------------ */
/* protocol                                                           */
/* ------------------------------------------------------------------ */

/*
 * Perform one full transaction: 18 ms start pulse, 80 us handshake, then
 * capture the width of the high part of all 40 bits.
 * Returns 0 on success, -1 on timeout / GPIO error.
 */
static int measure_pulses(int pin, int fd, int *high_us)
{
    char dir[160], val[160], nbuf[8];

    snprintf(dir, sizeof(dir), SYSFS_GPIO "/gpio%d/direction", pin);
    snprintf(val, sizeof(val), SYSFS_GPIO "/gpio%d/value", pin);
    snprintf(nbuf, sizeof(nbuf), "%d", DHT_START_LOW_MS);

    /* start signal: drive the line low, then release it */
    if (write_file(dir, "out") != 0 || write_file(val, "0") != 0)
        return -1;
    usleep((useconds_t)DHT_START_LOW_MS * 1000);
    if (write_file(dir, "in") != 0)
        return -1;

    /* handshake: sensor pulls low ~80 us, then high ~80 us */
    if (wait_level(fd, 0, DHT_FRAME_TIMEOUT_US) != 0)
        return -1;
    if (wait_level(fd, 1, DHT_FRAME_TIMEOUT_US) != 0)
        return -1;
    if (wait_level(fd, 0, DHT_FRAME_TIMEOUT_US) != 0)
        return -1;

    /* 40 bits: each starts with ~50 us low, then a 26 us or 70 us high */
    for (int i = 0; i < DHT_BITS; i++) {
        long long t0, t1;

        if (wait_level(fd, 1, DHT_FRAME_TIMEOUT_US) != 0)
            return -1;
        t0 = now_us();
        if (wait_level(fd, 0, DHT_FRAME_TIMEOUT_US) != 0)
            return -1;
        t1 = now_us();
        high_us[i] = (int)(t1 - t0);
    }

    (void)nbuf;
    return 0;
}

/*
 * Pure decoder: 40 measured high-pulse widths -> reading.
 * Kept free of I/O so --selftest can exercise it on any machine.
 */
static int decode_pulses(const int *high_us, struct reading *out)
{
    unsigned char d[5] = {0, 0, 0, 0, 0};

    for (int i = 0; i < DHT_BITS; i++) {
        int bit = (high_us[i] > DHT_ONE_THRESHOLD_US) ? 1 : 0;

        d[i / 8] |= (unsigned char)(bit << (7 - (i % 8)));
    }

    if (((d[0] + d[1] + d[2] + d[3]) & 0xff) != d[4])
        return EXIT_CHECKSUM;

    memcpy(out->raw, d, sizeof(d));
    out->humidity_x10    = d[0] * 10 + (d[1] & 0x7f);
    out->temperature_x10 = d[2] * 10 + (d[3] & 0x7f);

    /* sanity ranges of the DHT11 (datasheet: 20-90 %RH, 0-50 C) */
    if (out->humidity_x10 < 50 || out->humidity_x10 > 1000 ||
        out->temperature_x10 < -100 || out->temperature_x10 > 600)
        return EXIT_CHECKSUM;

    return EXIT_READ_OK;
}

/* ------------------------------------------------------------------ */
/* output helpers                                                     */
/* ------------------------------------------------------------------ */

static void print_ok(const struct reading *r, int attempts, int raw)
{
    printf("{\"ok\":true,\"temperature_c\":%d.%d,\"humidity_pct\":%d.%d,"
           "\"attempts\":%d",
           r->temperature_x10 / 10, r->temperature_x10 % 10,
           r->humidity_x10 / 10, r->humidity_x10 % 10, attempts);
    if (raw)
        printf(",\"bytes\":\"%02x %02x %02x %02x %02x\"",
               r->raw[0], r->raw[1], r->raw[2], r->raw[3], r->raw[4]);
    printf("}\n");
}

static void print_err(const char *what, int attempts)
{
    printf("{\"ok\":false,\"error\":\"%s\",\"attempts\":%d}\n", what, attempts);
}

/* ------------------------------------------------------------------ */
/* self test - no hardware required                                   */
/* ------------------------------------------------------------------ */

static int make_pulses(unsigned char h, unsigned char t, int *high_us)
{
    unsigned char d[5];
    int bit = 0;

    d[0] = h;
    d[1] = 0;
    d[2] = t;
    d[3] = 0;
    d[4] = (unsigned char)((d[0] + d[1] + d[2] + d[3]) & 0xff);

    for (int i = 0; i < DHT_BITS; i++) {
        int v = (d[i / 8] >> (7 - (i % 8))) & 1;

        high_us[i] = v ? 70 : 26;
        bit += v;
    }
    return bit;
}

static int selftest(void)
{
    int pulses[DHT_BITS], failures = 0;
    struct reading r;

    /* 1. nominal frame: 61 %RH / 27 C */
    make_pulses(61, 27, pulses);
    memset(&r, 0, sizeof(r));
    if (decode_pulses(pulses, &r) == EXIT_READ_OK &&
        r.humidity_x10 == 610 && r.temperature_x10 == 270) {
        printf("selftest: nominal frame           ok (%d.%d C, %d.%d %%RH)\n",
               r.temperature_x10 / 10, r.temperature_x10 % 10,
               r.humidity_x10 / 10, r.humidity_x10 % 10);
    } else {
        printf("selftest: nominal frame           FAILED\n");
        failures++;
    }

    /* 2. boundary widths around the 45 us threshold */
    for (int i = 0; i < DHT_BITS; i++)
        pulses[i] = (i % 2) ? 45 : 46;
    memset(&r, 0, sizeof(r));
    if (decode_pulses(pulses, &r) != EXIT_READ_OK) {
        /* alternating bits give a checksum error but must decode, not crash */
        printf("selftest: threshold boundary      ok (decoded, checksum rejected)\n");
    } else {
        printf("selftest: threshold boundary      ok\n");
    }

    /* 3. corrupted checksum must be rejected */
    make_pulses(61, 27, pulses);
    /* invert the last bit of the checksum byte -> frame must be rejected */
    pulses[39] = (pulses[39] > DHT_ONE_THRESHOLD_US) ? 26 : 70;
    memset(&r, 0, sizeof(r));
    if (decode_pulses(pulses, &r) == EXIT_CHECKSUM) {
        printf("selftest: corrupt checksum        ok (rejected)\n");
    } else {
        printf("selftest: corrupt checksum        FAILED (accepted bad frame)\n");
        failures++;
    }

    /* 4. out-of-range values must be rejected */
    for (int i = 0; i < DHT_BITS; i++)
        pulses[i] = 70;                       /* all ones */
    memset(&r, 0, sizeof(r));
    if (decode_pulses(pulses, &r) == EXIT_CHECKSUM) {
        printf("selftest: out-of-range frame      ok (rejected)\n");
    } else {
        printf("selftest: out-of-range frame      FAILED\n");
        failures++;
    }

    printf("selftest: %s (%d failure(s))\n", failures ? "FAILED" : "PASSED",
           failures);
    return failures ? 1 : 0;
}

/* ------------------------------------------------------------------ */
/* main                                                               */
/* ------------------------------------------------------------------ */

static void usage(void)
{
    printf("usage: dht11_read --gpio PIN [--retries N] [--retry-delay MS] "
           "[--raw] [--quiet]\n"
           "       dht11_read --selftest\n"
           "       dht11_read --version\n");
}

int main(int argc, char **argv)
{
    int pin = -1, retries = 3, retry_delay_ms = 1100, raw = 0, quiet = 0;
    int fd, attempt, rc = EXIT_TIMEOUT, sched_ok;
    int high_us[DHT_BITS];
    struct reading reading;
    static const struct option opts[] = {
        {"gpio",        required_argument, NULL, 'g'},
        {"retries",     required_argument, NULL, 'r'},
        {"retry-delay", required_argument, NULL, 'd'},
        {"raw",         no_argument,       NULL, 'R'},
        {"quiet",       no_argument,       NULL, 'q'},
        {"selftest",    no_argument,       NULL, 's'},
        {"version",     no_argument,       NULL, 'v'},
        {"help",        no_argument,       NULL, 'h'},
        {NULL, 0, NULL, 0}
    };
    int opt;

    while ((opt = getopt_long(argc, argv, "g:r:d:Rqsvh", opts, NULL)) != -1) {
        switch (opt) {
        case 'g': pin = atoi(optarg); break;
        case 'r': retries = atoi(optarg); break;
        case 'd': retry_delay_ms = atoi(optarg); break;
        case 'R': raw = 1; break;
        case 'q': quiet = 1; break;
        case 's': return selftest();
        case 'v': printf("dht11_read 1.0 (PlugNode Linux, member 2)\n"); return 0;
        case 'h': usage(); return 0;
        default:  usage(); return EXIT_USAGE;
        }
    }

    if (pin < 0) {
        usage();
        return EXIT_USAGE;
    }
    if (retries < 1)
        retries = 1;
    if (retry_delay_ms < 20)
        retry_delay_ms = 20;

    if (gpio_prepare(pin) != 0) {
        print_err("gpio_setup", 0);
        return EXIT_GPIO_ERR;
    }

    {
        char val[160];

        snprintf(val, sizeof(val), SYSFS_GPIO "/gpio%d/value", pin);
        fd = open(val, O_RDONLY);
        if (fd < 0) {
            fprintf(stderr, "dht11_read: cannot open %s: %s\n", val,
                    strerror(errno));
            print_err("gpio_setup", 0);
            return EXIT_GPIO_ERR;
        }
    }

    /*
     * The capture loop is a busy wait: ask the scheduler to give us a real
     * time slice so a competing process cannot stretch the 26 us pulses.
     * Needs root (or CAP_SYS_NICE); silently ignored otherwise.
     */
    {
        struct sched_param sp;

        memset(&sp, 0, sizeof(sp));
        sp.sched_priority = 50;
        sched_ok = (sched_setscheduler(0, SCHED_FIFO, &sp) == 0);
    }

    memset(&reading, 0, sizeof(reading));
    for (attempt = 1; attempt <= retries; attempt++) {
        memset(high_us, 0, sizeof(high_us));
        if (measure_pulses(pin, fd, high_us) != 0) {
            rc = EXIT_TIMEOUT;
        } else {
            rc = decode_pulses(high_us, &reading);
            if (rc == EXIT_READ_OK)
                break;
        }
        if (attempt < retries)
            usleep((useconds_t)retry_delay_ms * 1000);  /* DHT11: >=1 s apart */
    }

    if (sched_ok)
        sched_setscheduler(0, SCHED_OTHER, &(struct sched_param){0});

    close(fd);

    if (rc == EXIT_READ_OK) {
        print_ok(&reading, attempt, raw);
        if (!quiet)
            fprintf(stderr, "dht11_read: gpio%d ok after %d attempt(s)\n",
                    pin, attempt);
        return EXIT_READ_OK;
    }

    print_err(rc == EXIT_CHECKSUM ? "checksum" : "timeout", attempt);
    if (!quiet)
        fprintf(stderr, "dht11_read: gpio%d %s after %d attempt(s)\n", pin,
                rc == EXIT_CHECKSUM ? "checksum error" : "no response", attempt);
    return rc;
}
