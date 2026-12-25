#pragma once

#include <stddef.h>
#include <stdint.h>

#include "codec.h"

namespace buffer {

// Fixed-capacity circular buffer for telemetry captured while the network is
// unavailable. When full, the oldest entry is overwritten so the most recent
// readings are retained; dropped() counts those overwrites.
class TelemetryRingBuffer {
 public:
  static constexpr size_t kMaxCapacity = 32;

  explicit TelemetryRingBuffer(size_t capacity = kMaxCapacity);

  // Store one telemetry item. Returns true when stored (overwriting the oldest
  // entry if the buffer is full).
  bool push(const codec::Telemetry& item);

  // Remove and return the oldest item (FIFO). Returns false when empty.
  bool pop(codec::Telemetry& out);

  // Copy the oldest item without removing it. Returns false when empty.
  bool peek(codec::Telemetry& out) const;

  void clear();

  size_t size() const { return count_; }
  size_t capacity() const { return capacity_; }
  bool empty() const { return count_ == 0; }
  bool full() const { return count_ == capacity_; }
  uint32_t dropped() const { return dropped_; }

 private:
  codec::Telemetry items_[kMaxCapacity];
  size_t capacity_;
  size_t head_;  // next write index
  size_t tail_;  // next read index
  size_t count_;
  uint32_t dropped_;
};

}  // namespace buffer
