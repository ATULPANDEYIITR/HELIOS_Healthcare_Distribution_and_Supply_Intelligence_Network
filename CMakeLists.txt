cmake_minimum_required(VERSION 3.20)

project(HELIOS_Healthcare_Distribution_and_Supply_Intelligence_Network
        VERSION 1.2.0
        DESCRIPTION "Healthcare distribution inventory and supply intelligence"
        LANGUAGES CXX)

include(CTest)

add_library(helios_fefo INTERFACE)
target_include_directories(helios_fefo INTERFACE cpp/include)
target_compile_features(helios_fefo INTERFACE cxx_std_17)

add_executable(helios_native cpp/src/main.cpp)
target_link_libraries(helios_native PRIVATE helios_fefo)

if(BUILD_TESTING)
    add_executable(helios_fefo_tests cpp/tests/test_fefo.cpp)
    target_link_libraries(helios_fefo_tests PRIVATE helios_fefo)
    add_test(NAME helios_fefo_tests COMMAND helios_fefo_tests)
endif()
