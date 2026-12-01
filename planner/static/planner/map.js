"use strict";

const form = document.getElementById("planner");
const statusLine = document.getElementById("status");
const result = document.getElementById("result");
const map = L.map("map").fitBounds([[25, -125], [49, -67]]);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · Routing: <a href="https://map.project-osrm.org/about.html">FOSSGIS OSRM</a> · <a href="https://www.openstreetmap.org/fixthemap">Fix the map</a>',
}).addTo(map);
const overlays = L.layerGroup().addTo(map);
const usd = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
const number = new Intl.NumberFormat("en-US", {maximumFractionDigits: 2});
const latLng = ([lon, lat]) => [lat, lon];

function textNode(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}

function showPlan(data, apiURL) {
  const line = L.geoJSON(data.geometry, {style: {color: "#236447", weight: 5, opacity: .9}}).addTo(overlays);
  for (const [i, endpoint] of [data.start, data.finish].entries()) {
    const coords = i === 0 ? data.geometry.coordinates[0] : data.geometry.coordinates.at(-1);
    L.circleMarker(latLng(coords), {radius: 7, color: "#fff", fillColor: i ? "#14382e" : "#388053", fillOpacity: 1, weight: 2})
      .bindTooltip(textNode("span", endpoint.label)).addTo(overlays);
  }
  map.fitBounds(line.getBounds(), {padding: [28, 28], maxZoom: 15});
  document.getElementById("distance").textContent = number.format(data.distance_miles) + " mi";
  document.getElementById("gallons").textContent = number.format(data.fuel_used_gallons) + " gal";
  document.getElementById("spent").textContent = usd.format(data.total_spent_usd);
  document.getElementById("cost").textContent = usd.format(data.estimated_trip_fuel_cost_usd);
  const source = data.initial_price_source === "caller" ? "your starting price" : "the US snapshot median";
  document.getElementById("estimate-note").textContent =
    "Includes starting fuel consumed at " + usd.format(data.initial_price_usd_per_gallon) + "/gal (" + source + ").";
  document.getElementById("json").href = apiURL;
  document.getElementById("stops-heading").textContent = data.fuel_stops.length ? "Fuel stops (" + data.fuel_stops.length + ")" : "No fuel stops needed";
  const list = document.getElementById("stops");
  list.replaceChildren();
  data.fuel_stops.forEach((stop, i) => {
    const title = stop.name + " · " + stop.city + ", " + stop.state;
    const marker = L.marker(latLng(stop.coordinates), {
      title, icon: L.divIcon({className: "stop-marker", html: String(i + 1), iconSize: [25, 25], iconAnchor: [12, 12]}),
    }).bindPopup(textNode("strong", title)).addTo(overlays);
    const item = document.createElement("li");
    const button = textNode("button", stop.name, "station-name");
    button.addEventListener("click", () => {
      map.setView(marker.getLatLng(), 14);
      marker.openPopup();
      document.getElementById("map").scrollIntoView({block: "nearest"});
    });
    item.append(button, textNode("p", stop.city + ", " + stop.state + " · mile " + number.format(stop.route_mile), "station-detail"),
      textNode("p", number.format(stop.gallons_to_buy) + " gal × " + usd.format(stop.price_usd_per_gallon) + "/gal · " + usd.format(stop.cost_usd), "station-detail"));
    list.append(item);
  });
  result.hidden = false;
}

async function loadRoute() {
  const params = new URLSearchParams(new FormData(form));
  if (!params.get("initial_price")) params.delete("initial_price");
  const apiURL = "/api/route?" + params;
  const button = form.querySelector(".plan");
  button.disabled = true;
  result.hidden = true;
  overlays.clearLayers();
  statusLine.className = "";
  statusLine.textContent = "Finding the route and checking fuel stops…";
  try {
    const response = await fetch(apiURL);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error?.message || "The route could not be loaded.");
    showPlan(data, apiURL);
    history.replaceState(null, "", data.map_url);
    statusLine.textContent = "";
  } catch (error) {
    statusLine.className = "error";
    statusLine.textContent = error.message || "The route could not be loaded.";
  } finally {
    button.disabled = false;
  }
}

form.addEventListener("submit", event => {
  event.preventDefault();
  loadRoute();
});
const requested = new URLSearchParams(location.search);
if (requested.has("start") && requested.has("finish")) {
  for (const key of ["start", "finish", "initial_gallons", "initial_price"]) {
    if (requested.has(key)) form.elements[key].value = requested.get(key);
  }
  loadRoute();
}
