#pragma once

#include <algorithm>
#include <cctype>
#include <optional>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

namespace helios {

inline bool valid_iso_date(const std::string& value) {
    if (value.size() != 10 || value[4] != '-' || value[7] != '-') {
        return false;
    }
    for (std::size_t index = 0; index < value.size(); ++index) {
        if (index != 4 && index != 7 && !std::isdigit(static_cast<unsigned char>(value[index]))) {
            return false;
        }
    }
    const int year = std::stoi(value.substr(0, 4));
    const int month = std::stoi(value.substr(5, 2));
    const int day = std::stoi(value.substr(8, 2));
    if (year < 1 || month < 1 || month > 12) {
        return false;
    }
    const bool leap = (year % 4 == 0 && year % 100 != 0) || (year % 400 == 0);
    const int days_in_month[] = {31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 31, 30, 31, 30, 31};
    return day >= 1 && day <= days_in_month[month - 1];
}

struct Batch {
    std::string lot_number;
    std::optional<std::string> expiry_date;
    int quantity{};
    std::string received_at;
};

struct Allocation {
    std::string lot_number;
    int quantity{};
};

inline std::vector<Allocation> allocate_fefo(
    std::vector<Batch> batches,
    int requested_quantity,
    const std::string& as_of_date) {
    if (requested_quantity <= 0) {
        throw std::invalid_argument("requested quantity must be positive");
    }
    if (!valid_iso_date(as_of_date)) {
        throw std::invalid_argument("as-of date must be a valid YYYY-MM-DD calendar date");
    }
    for (const auto& batch : batches) {
        if (batch.quantity < 0) {
            throw std::invalid_argument("batch quantity cannot be negative");
        }
        if (batch.lot_number.empty()) {
            throw std::invalid_argument("lot number is required");
        }
        if (batch.expiry_date && !valid_iso_date(*batch.expiry_date)) {
            throw std::invalid_argument("expiry date must be a valid YYYY-MM-DD calendar date");
        }
    }

    batches.erase(std::remove_if(batches.begin(), batches.end(), [&](const Batch& batch) {
        return batch.quantity == 0 || (batch.expiry_date && *batch.expiry_date < as_of_date);
    }), batches.end());

    std::sort(batches.begin(), batches.end(), [](const Batch& left, const Batch& right) {
        return std::make_tuple(!left.expiry_date.has_value(), left.expiry_date.value_or("9999-12-31"),
                               left.received_at, left.lot_number) <
               std::make_tuple(!right.expiry_date.has_value(), right.expiry_date.value_or("9999-12-31"),
                               right.received_at, right.lot_number);
    });

    int remaining = requested_quantity;
    std::vector<Allocation> result;
    for (const auto& batch : batches) {
        const int taken = std::min(batch.quantity, remaining);
        if (taken > 0) {
            result.push_back({batch.lot_number, taken});
            remaining -= taken;
        }
        if (remaining == 0) {
            return result;
        }
    }
    throw std::runtime_error("insufficient unexpired stock: short by " + std::to_string(remaining) + " unit(s)");
}

}  // namespace helios
