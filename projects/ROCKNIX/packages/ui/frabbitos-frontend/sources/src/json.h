// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <string>
#include <utility>
#include <vector>

namespace fb {

// Small dependency-free JSON reader, sufficient for theme/config files.
class Json {
 public:
  enum Type { Null, Bool, Number, String, Array, Object };

  Type type = Null;
  bool boolean = false;
  double number = 0.0;
  std::string text;
  std::vector<Json> items;
  std::vector<std::pair<std::string, Json>> fields;

  static Json parse(const std::string& source, bool* ok = nullptr);

  bool isObject() const { return type == Object; }
  bool isArray() const { return type == Array; }
  bool has(const std::string& key) const;
  const Json& operator[](const std::string& key) const;
  const Json& at(size_t index) const;
  size_t size() const;

  std::string asString(const std::string& fallback = "") const;
  double asNumber(double fallback = 0.0) const;
  int asInt(int fallback = 0) const;
  bool asBool(bool fallback = false) const;
};

}  // namespace fb
