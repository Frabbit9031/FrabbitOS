// SPDX-License-Identifier: GPL-3.0-or-later
#include "json.h"

#include <cstdlib>

namespace fb {
namespace {

struct Parser {
  const std::string& s;
  size_t i = 0;
  bool ok = true;

  explicit Parser(const std::string& src) : s(src) {}

  void skipSpace() {
    while (i < s.size()) {
      char c = s[i];
      if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
        ++i;
      } else if (c == '/' && i + 1 < s.size() && s[i + 1] == '/') {
        while (i < s.size() && s[i] != '\n') ++i;
      } else {
        break;
      }
    }
  }

  bool consume(char c) {
    skipSpace();
    if (i < s.size() && s[i] == c) {
      ++i;
      return true;
    }
    return false;
  }

  static void appendUtf8(std::string& out, unsigned cp) {
    if (cp < 0x80) {
      out.push_back(static_cast<char>(cp));
    } else if (cp < 0x800) {
      out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
      out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp < 0x10000) {
      out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
      out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
      out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
      out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
      out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
      out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
      out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    }
  }

  std::string parseString() {
    std::string out;
    if (!consume('"')) {
      ok = false;
      return out;
    }
    while (i < s.size()) {
      char c = s[i++];
      if (c == '"') return out;
      if (c != '\\') {
        out.push_back(c);
        continue;
      }
      if (i >= s.size()) break;
      char e = s[i++];
      switch (e) {
        case '"': out.push_back('"'); break;
        case '\\': out.push_back('\\'); break;
        case '/': out.push_back('/'); break;
        case 'b': out.push_back('\b'); break;
        case 'f': out.push_back('\f'); break;
        case 'n': out.push_back('\n'); break;
        case 'r': out.push_back('\r'); break;
        case 't': out.push_back('\t'); break;
        case 'u': {
          if (i + 4 > s.size()) {
            ok = false;
            return out;
          }
          unsigned cp = static_cast<unsigned>(strtoul(s.substr(i, 4).c_str(), nullptr, 16));
          i += 4;
          if (cp >= 0xD800 && cp <= 0xDBFF && i + 6 <= s.size() && s[i] == '\\' && s[i + 1] == 'u') {
            unsigned lo = static_cast<unsigned>(strtoul(s.substr(i + 2, 4).c_str(), nullptr, 16));
            i += 6;
            cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
          }
          appendUtf8(out, cp);
          break;
        }
        default: ok = false; return out;
      }
    }
    ok = false;
    return out;
  }

  Json parseValue() {
    skipSpace();
    Json v;
    if (i >= s.size()) {
      ok = false;
      return v;
    }
    char c = s[i];
    if (c == '{') {
      ++i;
      v.type = Json::Object;
      if (consume('}')) return v;
      while (ok) {
        skipSpace();
        std::string key = parseString();
        if (!ok) break;
        if (!consume(':')) {
          ok = false;
          break;
        }
        Json child = parseValue();
        if (!ok) break;
        v.fields.emplace_back(key, std::move(child));
        if (consume(',')) continue;
        if (consume('}')) break;
        ok = false;
      }
      return v;
    }
    if (c == '[') {
      ++i;
      v.type = Json::Array;
      if (consume(']')) return v;
      while (ok) {
        Json child = parseValue();
        if (!ok) break;
        v.items.push_back(std::move(child));
        if (consume(',')) continue;
        if (consume(']')) break;
        ok = false;
      }
      return v;
    }
    if (c == '"') {
      v.type = Json::String;
      v.text = parseString();
      return v;
    }
    if (c == 't' && s.compare(i, 4, "true") == 0) {
      i += 4;
      v.type = Json::Bool;
      v.boolean = true;
      return v;
    }
    if (c == 'f' && s.compare(i, 5, "false") == 0) {
      i += 5;
      v.type = Json::Bool;
      return v;
    }
    if (c == 'n' && s.compare(i, 4, "null") == 0) {
      i += 4;
      return v;
    }
    char* end = nullptr;
    double num = strtod(s.c_str() + i, &end);
    if (end && end != s.c_str() + i) {
      i = static_cast<size_t>(end - s.c_str());
      v.type = Json::Number;
      v.number = num;
      return v;
    }
    ok = false;
    return v;
  }
};

const Json kNull;

}  // namespace

Json Json::parse(const std::string& source, bool* ok) {
  Parser p(source);
  Json v = p.parseValue();
  if (ok) *ok = p.ok;
  return v;
}

bool Json::has(const std::string& key) const {
  for (const auto& f : fields) {
    if (f.first == key) return true;
  }
  return false;
}

const Json& Json::operator[](const std::string& key) const {
  for (const auto& f : fields) {
    if (f.first == key) return f.second;
  }
  return kNull;
}

const Json& Json::at(size_t index) const {
  if (index < items.size()) return items[index];
  return kNull;
}

size_t Json::size() const {
  if (type == Array) return items.size();
  if (type == Object) return fields.size();
  return 0;
}

std::string Json::asString(const std::string& fallback) const {
  if (type == String) return text;
  return fallback;
}

double Json::asNumber(double fallback) const {
  if (type == Number) return number;
  if (type == String) return atof(text.c_str());
  return fallback;
}

int Json::asInt(int fallback) const {
  return static_cast<int>(asNumber(fallback));
}

bool Json::asBool(bool fallback) const {
  if (type == Bool) return boolean;
  if (type == Number) return number != 0.0;
  return fallback;
}

}  // namespace fb
