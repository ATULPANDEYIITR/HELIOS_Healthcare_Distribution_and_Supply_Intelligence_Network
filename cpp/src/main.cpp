#include "helios/fefo.hpp"

#include <iostream>
#include <vector>

int main() {
    const std::vector<helios::Batch> sample{
        {"LOT-2027-02", std::string("2027-02-28"), 12, "2026-12-01"},
        {"LOT-2027-01", std::string("2027-01-31"), 8, "2026-12-02"},
        {"LOT-NO-EXPIRY", std::nullopt, 20, "2026-11-15"},
    };

    try {
        const auto allocations = helios::allocate_fefo(sample, 10, "2026-12-23");
        std::cout << "HELIOS native FEFO allocator\n";
        for (const auto& allocation : allocations) {
            std::cout << allocation.lot_number << ": " << allocation.quantity << '\n';
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "HELIOS error: " << error.what() << '\n';
        return 1;
    }
}
