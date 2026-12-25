#include "ring_buffer.h"

namespace buffer {

TelemetryRingBuffer::TelemetryRingBuffer(size_t capacity)
    : capacity_(capacity == 0 ? 1
                              : (capacity > kMaxCapacity ? kMaxCapacity
                                                         : capacity)),
      head_(0),
      tail_(0),
      count_(0),
      dropped_(0) {}

bool TelemetryRingBuffer::push(const codec::Telemetry& item) {
  if (count_ == capacity_) {
    // Buffer full: drop the oldest entry and advance the read index.
    tail_ = (tail_ + 1) % capacity_;
    --count_;
    ++dropped_;
  }
  items_[head_] = item;
  head_ = (head_ + 1) % capacity_;
  ++count_;
  return true;
}

bool TelemetryRingBuffer::pop(codec::Telemetry& out) {
  if (count_ == 0) return false;
  out = items_[tail_];
  tail_ = (tail_ + 1) % capacity_;
  --count_;
  return true;
}

bool TelemetryRingBuffer::peek(codec::Telemetry& out) const {
  if (count_ == 0) return false;
  out = items_[tail_];
  return true;
}

void TelemetryRingBuffer::clear() {
  head_ = 0;
  tail_ = 0;
  count_ = 0;
  dropped_ = 0;
}

}  // namespace buffer
