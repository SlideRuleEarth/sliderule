message (STATUS "Including gem15 dataset")

target_compile_definitions (slideruleLib PUBLIC __gem15__)

target_sources(slideruleLib
    PRIVATE
        ${CMAKE_CURRENT_LIST_DIR}/package/gem15.cpp
        ${CMAKE_CURRENT_LIST_DIR}/package/Gem15Raster.cpp
)

target_include_directories (slideruleLib
    PUBLIC
        $<INSTALL_INTERFACE:${INCDIR}>
        $<BUILD_INTERFACE:${CMAKE_CURRENT_LIST_DIR}>/package
)

install (
    FILES
        ${CMAKE_CURRENT_LIST_DIR}/package/gem15.h
        ${CMAKE_CURRENT_LIST_DIR}/package/Gem15Raster.h
    DESTINATION
        ${INCDIR}
)

install (
    FILES
        ${CMAKE_CURRENT_LIST_DIR}/data/gem15_tiles.geojson
    DESTINATION
        ${CONFDIR}
)
