// name: amass_library_version
// description: Returns the version a client-side library reports of itself in the running page. It reads one property of the page's window, named by a dotted path such as jQuery.fn.jquery, and returns {version, read_from} when that property holds a version (the first word of it, when a build lists what it leaves out after the version), or nothing. It calls no function and changes nothing in the page.
// type: vdi_plugin

// Copyright © by Jeff Foley 2017-2026. All rights reserved.
// Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
// SPDX-License-Identifier: Apache-2.0

var path = typeof arguments[0] === "string" ? arguments[0] : "";
if (!/^[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*){0,5}$/.test(path)) {
  return null;
}
var value = window;
var names = path.split(".");
for (var i = 0; i < names.length; i++) {
  if (value === null || value === undefined) {
    return null;
  }
  try {
    value = value[names[i]];
  } catch (e) {
    return null;
  }
}
if (typeof value === "number" && isFinite(value)) {
  value = String(value);
}
if (typeof value !== "string") {
  return null;
}
// a build that leaves parts out lists them after its version
// ("3.5.1 -ajax,-effects"): the version is the first word
value = value.trim().split(/\s+/)[0];
// a version as libraries write one: numbers and dots first, then at most a
// short suffix (1.8.3, 4.6.2, 2.0.0-rc.1); a placeholder left by a custom
// build ("%VERSION%") is not one
if (value.length > 40 || !/^v?\d+(\.\d+){0,3}([.+_-][0-9A-Za-z.+_-]*)?$/.test(value)) {
  return null;
}
return { version: value.replace(/^v/, ""), read_from: path };
