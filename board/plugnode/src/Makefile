# DHT11 GPIO helper for PlugNode Linux (member 2)
#
# Native build on the Pi / on your dev machine:
#     make            -> ./dht11_read
#     make selftest   -> runs the decoder self test, no hardware needed
#
# Cross build (called with the Buildroot toolchain by post-build.sh):
#     make CC=$HOST_DIR/bin/arm-buildroot-linux-gnueabihf-gcc

CC      ?= cc
CFLAGS  ?= -O2 -Wall -Wextra -Wno-unused-parameter
LDFLAGS ?=
TARGET   = dht11_read
SRC      = dht11_read.c

all: $(TARGET)

$(TARGET): $(SRC)
	$(CC) $(CFLAGS) -o $@ $(SRC) $(LDFLAGS)

selftest: $(TARGET)
	./$(TARGET) --selftest

install: $(TARGET)
	install -D -m 755 $(TARGET) $(DESTDIR)/opt/plugnode/bin/$(TARGET)

clean:
	rm -f $(TARGET)

.PHONY: all selftest install clean
