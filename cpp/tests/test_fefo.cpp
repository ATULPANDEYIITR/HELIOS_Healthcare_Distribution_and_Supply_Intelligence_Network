#include "helios/fefo.hpp"

#include <stdexcept>
#include <string>
#include <vector>

namespace {
void expect(bool condition, const std::string& message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

void test_fefo_order_and_split() {
    const std::vector<helios::Batch> batches{
        {"LATE", std::string("2027-06-30"), 10, "2026-01-01"},
        {"EARLY", std::string("2027-01-31"), 4, "2026-02-01"},
        {"NO-EXPIRY", std::nullopt, 20, "2025-01-01"},
    };
    const auto result = helios::allocate_fefo(batches, 7, "2026-12-23");
    expect(result.size() == 2, "allocation should span two lots");
    expect(result[0].lot_number == "EARLY" && result[0].quantity == 4, "earliest expiry must be used first");
    expect(result[1].lot_number == "LATE" && result[1].quantity == 3, "second lot should cover remaining demand");
}

void test_expired_batch_is_skipped() {
    const std::vector<helios::Batch> batches{
        {"EXPIRED", std::string("2026-12-22"), 100, "2026-01-01"},
        {"VALID", std::string("2027-01-01"), 5, "2026-01-02"},
    };
    const auto result = helios::allocate_fefo(batches, 5, "2026-12-23");
    expect(result.size() == 1 && result[0].lot_number == "VALID", "expired stock must not be allocated");
}

void test_insufficient_stock_fails() {
    bool failed = false;
    try {
        (void)helios::allocate_fefo({{"LOT", std::string("2027-01-01"), 2, "2026-01-01"}}, 3, "2026-12-23");
    } catch (const std::runtime_error&) {
        failed = true;
    }
    expect(failed, "insufficient stock must raise an error");
}

void test_no_expiry_is_used_after_dated_lots() {
    const std::vector<helios::Batch> batches{
        {"NO-EXPIRY", std::nullopt, 5, "2025-01-01"},
        {"DATED", std::string("2027-01-01"), 2, "2026-01-01"},
    };
    const auto result = helios::allocate_fefo(batches, 3, "2026-12-23");
    expect(result.size() == 2, "allocation should use the remaining undated quantity last");
    expect(result[0].lot_number == "DATED" && result[0].quantity == 2, "dated stock must be preferred");
    expect(result[1].lot_number == "NO-EXPIRY" && result[1].quantity == 1, "undated stock is the fallback");
}

void test_gregorian_leap_year_dates() {
    expect(helios::valid_iso_date("2024-02-29"), "a leap day in a leap year must be valid");
    expect(!helios::valid_iso_date("2025-02-29"), "February 29 must be rejected in a common year");
    expect(!helios::valid_iso_date("1900-02-29"), "a century year not divisible by 400 is not a leap year");
    expect(helios::valid_iso_date("2000-02-29"), "a century year divisible by 400 is a leap year");
}

void test_invalid_date_fails() {
    bool failed = false;
    try {
        (void)helios::allocate_fefo({}, 1, "2026-99-99");
    } catch (const std::invalid_argument&) {
        failed = true;
    }
    expect(failed, "invalid calendar dates must fail");
}

void test_invalid_quantity_fails() {
    bool failed = false;
    try {
        (void)helios::allocate_fefo({}, 0, "2026-12-23");
    } catch (const std::invalid_argument&) {
        failed = true;
    }
    expect(failed, "zero requested quantity must fail");
}
}  // namespace

int main() {
    test_fefo_order_and_split();
    test_expired_batch_is_skipped();
    test_insufficient_stock_fails();
    test_no_expiry_is_used_after_dated_lots();
    test_gregorian_leap_year_dates();
    test_invalid_date_fails();
    test_invalid_quantity_fails();
}
