# Hosted compilation observes file identity, including ctime. Some CMake
# versions reset permissions on configure_file outputs even when the contents
# match. Keep the configure dependency even when we avoid touching the output.
function(nebula_copy_build_input source destination)
  if(NOT CMAKE_SCRIPT_MODE_FILE)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
      "${source}" "${destination}")
  endif()
  if(IS_SYMLINK "${destination}" OR IS_DIRECTORY "${destination}")
    message(FATAL_ERROR "Expected a file at build input ${destination}")
  endif()
  if(EXISTS "${destination}")
    file(SHA256 "${source}" input_hash)
    file(SHA256 "${destination}" staged_hash)
    if(input_hash STREQUAL staged_hash)
      return()
    endif()
  endif()
  configure_file("${source}" "${destination}" COPYONLY)
endfunction()

function(nebula_configure_header source destination)
  get_filename_component(name "${destination}" NAME)
  set(rendered "${CMAKE_CURRENT_BINARY_DIR}/CMakeFiles/nebula-config/${name}")
  configure_file("${source}" "${rendered}")
  nebula_copy_build_input("${rendered}" "${destination}")
endfunction()
