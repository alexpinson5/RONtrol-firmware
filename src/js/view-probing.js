/******************************************************************************\

                  This file is part of the Buildbotics firmware.

         Copyright (c) 2015 - 2023, Buildbotics LLC, All rights reserved.

          This Source describes Open Hardware and is licensed under the
                                  CERN-OHL-S v2.

          You may redistribute and modify this Source and make products
     using it under the terms of the CERN-OHL-S v2 (https:/cern.ch/cern-ohl).
            This Source is distributed WITHOUT ANY EXPRESS OR IMPLIED
     WARRANTY, INCLUDING OF MERCHANTABILITY, SATISFACTORY QUALITY AND FITNESS
      FOR A PARTICULAR PURPOSE. Please see the CERN-OHL-S v2 for applicable
                                   conditions.

                 Source location: https://github.com/buildbotics

       As per CERN-OHL-S v2 section 4, should You produce hardware based on
     these sources, You must maintain the Source Location clearly visible on
     the external case of the CNC Controller or other product you make using
                                   this Source.

                 For more information, email info@buildbotics.com

\******************************************************************************/


const TABS = ['routines', 'toolsetter', 'spindle']

// Matches src/py/bbctrl/Toolsetter.py and OffsetTable.py
const TOOL_PROBE = 'input-tool-probe'
const FIRST_TOOL = 1
const LAST_TOOL  = 99
const POSITION_SETTINGS = ['x', 'y', 'safe-z']
const PROBING_SETTINGS  =
      ['max-travel', 'nose-travel', 'seek-velocity', 'latch-velocity',
       'latch-backoff']


module.exports = {
  template: '#view-probing-template',
  props: ['config', 'template', 'state'],


  data() {
    return {
      tab: 'routines',
      modified: false,
      position_settings: POSITION_SETTINGS,
      probing_settings: PROBING_SETTINGS
    }
  },


  events: {
    route(path) {this.route(path)},


    async 'route-changing'(path, cancel) {
      if (!this.modified || path[0] == 'probing') return
      cancel()

      let result = await this.$root.open_dialog({
        header: 'Save toolsetter settings?',
        body:   'Changes to the toolsetter settings have not been saved.  ' +
                'Would you like to save them now?',
        width:  '320px',
        buttons: [
          {text: 'Cancel',  title: 'Stay on the Probing page.'},
          {text: 'Discard', title: 'Discard toolsetter changes.'},
          {text: 'Save',    title: 'Save toolsetter settings.',
           class: 'button-success'}
        ]})

      if (result == 'cancel')  return
      if (result == 'save')    await this.save()
      if (result == 'discard') await this.discard()

      location.hash = path.join(':')
    },


    'input-changed'() {
      this.modified = true
      return false
    }
  },


  // The route event may come before this view exists
  ready() {this.route(location.hash.substr(1).split(':'))},


  computed: {
    metric() {return !this.state.imperial},
    units() {return this.metric ? 'mm' : 'in'},
    // Empty until the config loads, or if it predates the toolsetter
    settings() {return this.config.toolsetter || {}},
    enabled() {return !!this.settings['toolsetter-enabled']},
    idle() {return this.state.cycle == 'idle' && this.state.xx == 'READY'},


    reference() {
      let table = this.state.offset_table
      return table ? table.tool_reference.z : undefined
    },


    has_reference() {
      return typeof this.reference == 'number' && this.reference != 0
    },


    // Ids of the pins the tool probe is mapped to, in the saved config
    tool_probe_pins() {
      let pins = this.template['io-map'].pins
      let map = this.config['io-map'] || []
      let ids = []

      for (let i = 0; i < map.length && i < pins.length; i++)
        if (map[i].function == TOOL_PROBE) ids.push(pins[i].id)

      return ids
    },


    tool_probe_state() {
      if (this.state.tw === 1) return 'Triggered'
      if (this.state.tw === 0) return 'Clear'
      return 'Unknown'
    },


    tool() {
      let tool = this.state.tool
      return FIRST_TOOL <= tool && tool <= LAST_TOOL ? tool : undefined
    },


    tool_length() {
      let table = this.state.offset_table
      if (!table || typeof this.tool == 'undefined') return
      return table.tools[this.tool].z
    },


    has_machine_position() {
      return ['xp', 'yp', 'zp'].every(v => typeof this.state[v] == 'number')
    },


    // The planner has the final say, see Toolsetter.refusals()
    can_move() {return this.idle && !this.modified && this.enabled},


    can_measure() {
      return this.can_move && this.has_reference &&
        this.tool_probe_pins.length != 0 && this.state.tw === 0 &&
        typeof this.tool != 'undefined'
    },


    can_measure_nose() {
      return this.can_move && this.tool_probe_pins.length != 0 &&
        this.state.tw === 0
    }
  },


  methods: {
    route(path) {
      if (path[0] == 'probing' && TABS.indexOf(path[1]) != -1)
        this.tab = path[1]
    },


    show_tab(tab) {this.tab = tab},
    key(name) {return 'toolsetter-' + name},


    format(mm) {
      if (typeof mm != 'number') return ''
      return this.metric ? mm.toFixed(3) : (mm / 25.4).toFixed(4)
    },


    // Text typed in the current units to millimeters, or undefined
    parse(text) {
      text = ('' + text).trim()
      if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(text)) return
      let value = parseFloat(text)
      return this.metric ? value : value * 25.4
    },


    async set_reference(e) {
      let mm = this.parse(e.target.value)
      if (typeof mm == 'undefined' || mm == this.reference) {
        e.target.value = this.format(this.reference)
        return
      }

      try {
        await this.$api.put('offsets', {tool_reference: {z: mm}})
      } catch (err) {
        e.target.value = this.format(this.reference) // The API reports it
      }
    },


    reference_from_machine() {
      this.$api.put('offsets', {tool_reference: {z: this.state.zp}})
    },


    position_from_machine() {
      this.settings['toolsetter-x'] = this.state.xp
      this.settings['toolsetter-y'] = this.state.yp
      this.modified = true
    },


    async measure_nose() {
      let body = '<p>Remove the tool.  The machine will move to the ' +
          'toolsetter and touch it with the bare spindle nose.</p>'

      if (typeof this.tool != 'undefined')
        body += '<p><b>The controller has T' + this.tool + ' loaded.</b></p>'

      if (this.has_reference)
        body += '<p>This replaces the current reference, ' +
          this.format(this.reference) + ' ' + this.units + '.  Tools ' +
          'already measured must be measured again.</p>'

      let result = await this.$root.open_dialog({
        icon:   'exclamation-triangle',
        header: 'Is the spindle empty?',
        body,
        width:  '400px',
        buttons: [
          {text: 'Cancel', title: 'Do not move the machine.'},
          {text: 'Spindle is empty', action: 'measure',
           title: 'Move to the toolsetter and measure the nose (M139).',
           class: 'button-success'}
        ]})

      // The machine may have changed state while the dialog was open
      if (result == 'measure' && this.can_measure_nose) this.send('M139')
    },


    async save() {
      await this.$api.put('config/save', this.config)
      this.modified = false
    },


    async discard() {
      await this.$root.update()
      this.modified = false
    },


    send(gcode) {this.$dispatch('send', gcode)}
  }
}
