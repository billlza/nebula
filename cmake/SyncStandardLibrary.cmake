cmake_minimum_required(VERSION 3.20)

# Called in the build directory. A compiler can be reading these files while
# an incremental build runs, so keep identical modules and their identities.
set(source "${CMAKE_CURRENT_LIST_DIR}/../std")
set(destination "${CMAKE_CURRENT_BINARY_DIR}/generated/std")
if(IS_SYMLINK "${CMAKE_CURRENT_BINARY_DIR}/generated" OR IS_SYMLINK "${destination}")
  message(FATAL_ERROR "Expected a private build-tree standard library directory")
endif()
file(GLOB_RECURSE modules RELATIVE "${source}" "${source}/*.nb")
if(NOT modules)
  message(FATAL_ERROR "No standard library modules found in ${source}")
endif()

file(MAKE_DIRECTORY "${destination}")
file(GLOB_RECURSE staged LIST_DIRECTORIES true RELATIVE "${destination}" "${destination}/*")
foreach(entry IN LISTS staged)
  if(IS_SYMLINK "${destination}/${entry}")
    message(FATAL_ERROR "Unexpected link in the generated standard library: ${entry}")
  endif()
endforeach()

foreach(module IN LISTS modules)
  if(IS_DIRECTORY "${destination}/${module}")
    message(FATAL_ERROR "Expected a file at generated standard library module ${module}")
  endif()
  # configure_file can reset permissions even when its byte comparison
  # succeeds, changing ctime. Leave equal files completely untouched.
  if(EXISTS "${destination}/${module}")
    file(SHA256 "${source}/${module}" input_hash)
    file(SHA256 "${destination}/${module}" staged_hash)
    if(input_hash STREQUAL staged_hash)
      continue()
    endif()
  endif()
  configure_file("${source}/${module}" "${destination}/${module}" COPYONLY)
endforeach()

# Only remove retired modules after all current inputs have been copied.
foreach(entry IN LISTS staged)
  if(entry MATCHES "[.]nb$" AND NOT entry IN_LIST modules AND
     NOT IS_DIRECTORY "${destination}/${entry}")
    file(REMOVE "${destination}/${entry}")
    if(EXISTS "${destination}/${entry}")
      message(FATAL_ERROR "Could not remove retired standard library module: ${entry}")
    endif()
  endif()
endforeach()
