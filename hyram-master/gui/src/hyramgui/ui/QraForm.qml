/* Copyright 2015-2025 National Technology & Engineering Solutions of Sandia, LLC (NTESS).
 * Under the terms of Contract DE-NA0003525 with NTESS, the U.S. Government retains certain rights in this software.

 * You should have received a copy of the GNU General Public License along with HyRAM+.
 * If not, see https://www.gnu.org/licenses/.
 */

import QtQuick 2.12
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Window
import QtQuick.Controls.Material 2.12

import "../hygu/ui/components"
import "../hygu/ui/components/buttons"
import "../hygu/ui/parameters"
import "../hygu/ui/pages"
import "components"
import "parameters"
import hyram.classes


FormPage {
    property int componentFieldW: 320;
    property int occGroupPk: 0;
    property int alertStatus: 1;
    property string alertMsg: "";
    property bool hasAlert: alertStatus !== 1;

    Connections {
        target: app_form

        function onAlertChanged(genMsg, genLevel) {
            updateAlerts();
        }
    }

    function updateAlerts() {
        // Get shared-state and QRA ValidationResponses separately
        var resp = app_form.check_valid_shared_state();
        alertStatus = parseInt(resp[0]);
        alertMsg = "" + resp[1];

        // update status/msg for QRA if shared state is valid
        if (!hasAlert)
        {
            resp = app_form.check_valid_qra();
            alertStatus = parseInt(resp[0]);
            alertMsg = "" + resp[1];
        }
    }

    function scrollToSection1()
    {
        paramContainer.contentY = sectionSystemDescrip.y;
    }

    function scrollToSection2()
    {
        paramContainer.contentY = sectionFreqs.y + 360;
    }

    function scrollToSection3()
    {
        paramContainer.contentY = sectionConseqModels.y + 284;
    }


    function refreshForm()
    {
        var diffKeys = app_form.get_diff_keys;
        if (diffKeys.indexOf('occupant_data') > -1)
        {
            setUiOccupantData();
        }
        if (diffKeys.indexOf('ignition_data') > -1)
        {
            setUiIgnitionData();
        }

        // Pipe diameter is supplied through the shared editable parameter.

        var isUnchoked = app_form.is_unchoked;
        massFlowLeakSelector.enabled = isUnchoked || wall_analysis_enabled_c.value;
        massFlowLeakSelector.opacity = massFlowLeakSelector.enabled ? 1 : fadeVal;
        massFlowInput.enabled = isUnchoked;
        massFlowInput.opacity = isUnchoked ? 1 : fadeVal;

        updateAlerts();
    }

    // ==================
    // OCCUPANT FUNCTIONS

    /**
     * Adds new occupant group and persists to db.
     * @param index
     */
    function addOccupantGroup() {
        var field;
        var comp = Qt.createComponent("components/OccupantField.qml");
        if (comp.status === Component.Ready) {
            field = comp.createObject(occupantContainer);
            setModelOccupantData();
        }
    }

    /**
     * Removes selected occupant group and persists to db.
     * @param index
     */
    function removeOccupantGroup(obj) {
        if (occupantContainer.children.length === 1) return;

        obj.isAlive = false;
        obj.destroy();
        setModelOccupantData();
    }

    /**
     * Updates UI display of occupant groups based on model data.
     * @constructor
     */
    function setUiOccupantData()
    {
        var occDataStr = app_form.occupant_data;
        var occDataArr = JSON.parse(occDataStr);
        var nStaleFields = occupantContainer.children.length;
        var nNewFields = occDataArr.length;

        // clear stale
        for (let i = 0; i < nStaleFields; i++)
        {
            var obj = occupantContainer.children[i];
            if (obj.isAlive)
            {
                obj.isAlive = false;
                obj.destroy();
            }
        }

        for (let i = 0; i < nNewFields; i++)
        {
            var field;
            var objData = occDataArr[i];
            var comp = Qt.createComponent("components/OccupantField.qml");
            field = comp.createObject(occupantContainer);
            if (comp.status === Component.Ready)
            {
                field.setFromModel(objData);
            }
        }
    }

    /**
     * Updates backend model data of occupant groups.
     */
    function setModelOccupantData()
    {
        var arr = [];
        var grps = occupantContainer.children;
        for (let i=0; i<grps.length; i++)
        {
            var obj = grps[i];
            if (obj.isAlive)
            {
                arr.push(obj.getData());
            }
        }

        var jsonStr = JSON.stringify(arr);
        app_form.set_occupant_data(jsonStr);
    }

    // ==================
    // IGNITION FUNCTIONS
    function addIgnition() {
        if (newIgnitionInput.isNull) return;

        var threshold = parseFloat(newIgnitionInput.value);
        if (!isNaN(threshold))
        {
            app_form.add_ignition(threshold);
        }
    }

    /**
     * Removes selected Ignition and persists to db.
     * @param index
     */
    function removeIgnition(index) {
        if (ignitionContainer.children.length === 1) return;

        app_form.remove_ignition(index)
    }

    /**
     * Updates UI display of ignition groups based on model data.
     * @constructor
     */
    function setUiIgnitionData()
    {
        var ignDataStr = app_form.ignition_data;
        var ignDataArr = JSON.parse(ignDataStr);
        var nStaleFields = ignitionContainer.children.length;
        var nNewFields = ignDataArr.length;

        // clear stale
        for (let i = 0; i < nStaleFields; i++)
        {
            var obj = ignitionContainer.children[i];
            if (obj.isAlive)
            {
                obj.isAlive = false;
                obj.destroy();
            }
        }

        for (let i = 0; i < nNewFields; i++)
        {
            var field;
            var objData = ignDataArr[i];
            var comp = Qt.createComponent("components/IgnitionField.qml");
            field = comp.createObject(ignitionContainer);
            if (comp.status === Component.Ready)
            {
                // disallow deletion if only 2 elems, or if rendering final elem
                var hideDelete = i === nNewFields - 1 || nNewFields <= 2;
                field.setFromModel(objData, i, hideDelete);
            }
        }
    }

    /**
     * Updates backend model data of single ignition entry.
     */
    function setModelIgnitionData(index)
    {
        if (ignitionContainer.children.length > index)
        {
            var ign = ignitionContainer.children[index];
            if (ign.isAlive)
            {
                var jsonStr = JSON.stringify(ign.getData());
                app_form.set_ignition_data(index, jsonStr);
            }
        }
        // var arr = [];
        // var grps = ignitionContainer.children;
        // for (let i=0; i<grps.length; i++)
        // {
        //     var obj = grps[i];
        //     if (obj.isAlive)
        //     {
        //         arr.push(obj.getData());
        //     }
        // }
        //
        // var jsonStr = JSON.stringify(arr);
        // app_form.set_ignition_data(jsonStr);
    }


    Component.onCompleted:
    {
        refreshForm();
        setUiOccupantData();
        setUiIgnitionData();
    }

    ColumnLayout {
        width: parent.width;
        anchors.fill: parent  // expand height when window expands

        // Form header
        Text {
            font.pointSize: header1FontSize
            id: formHeader
            font.weight: 600
            Layout.leftMargin: 10
            text: "정량적 위험성 평가 (QRA)"
        }

        Rectangle {
            height: 2
            Layout.fillWidth: true
            Layout.leftMargin: 10
            Layout.rightMargin: 4
            color: Material.color(Material.Blue, Material.Shade400)
        }
        Text {
            font.pointSize: contentFontSize + 1
            id: formDescrip
            font.italic: true
            Layout.leftMargin: 10
            text: ("수소 및 기타 대체 연료에 대한 시스템 위험도를 추정합니다.\n" +
            "서로 다른 방출 크기에 따른 제트 화염 및 과압의 결과와 사망 위험도를 포함하며,\n" +
            "각 크기별 발생 빈도를 예측할 수 있습니다.")
            wrapMode: Text.WordWrap
            textFormat: Text.RichText
            Layout.preferredWidth: 750
            Layout.maximumWidth: 750
        }

        Item {
            id: inputSpacer2
            Layout.preferredHeight: 4
        }

        FlickableForm
        {
            id: paramContainer
            contentHeight: paramLayout1.height + paramLayout2.height + paramLayout3.height + 120
            h: 400
            Layout.fillHeight: true

            // ==========================
            // ==== Parameter Inputs ====
            Item {
                id: paramColContainer
                Layout.fillHeight: true
                height: paramLayout1.height + paramLayout2.height + paramLayout3.height

                ColumnLayout {
                    id: paramLayout1

                    FormSectionHeader {
                        id: sectionSystemDescrip
                        title: "시스템 설명";
                        Layout.topMargin: 10
                        iconSrc: 'building-user-solid'
                    }

                    FormSectionHeader2 { title: "운전 및 환경조건" }
                    Header3Description {
                        txt: ("해석 대상 연료, 방출 유체 상태, 운전조건 및 주변 환경조건을 설정합니다. " +
                              "이 항목은 좌측 ‘공통 상태 → 공통 입력값’과 같은 값을 공유하며, " +
                              "어느 화면에서 수정해도 동일한 해석 입력에 반영됩니다.")
                        Layout.bottomMargin: 5
                    }
                    ChoiceParamField {
                        param: fuel_mix_c
                        tipText: "해석 대상 연료 또는 연료 혼합물을 선택합니다."
                        Layout.preferredWidth: componentFieldW
                        selector.onActivated: {
                            app_form.set_fuel_mix(selector.currentIndex);
                        }
                    }
                    ChoiceParamField {
                        param: rel_phase_c
                        tipText: "방출 유체의 상(phase) 상태를 선택합니다."
                        Layout.preferredWidth: componentFieldW
                    }
                    BoolParamField {
                        param: rel_p_abs_c
                        Layout.preferredWidth: componentFieldW
                    }
                    FloatParamField {
                        param: rel_t_c
                        tipText: "방출원 상류의 유체 온도를 입력합니다."
                        Layout.preferredWidth: componentFieldW
                        enabled: rel_phase_c.value === 'fluid'
                        opacity: rel_phase_c.value === 'fluid' ? 1 : fadeVal
                    }
                    FloatParamField {
                        param: rel_p_c
                        tipText: "방출원 상류의 운전압력을 입력합니다. 절대압력 여부를 함께 확인하세요."
                        Layout.preferredWidth: componentFieldW
                    }
                    FloatParamField {
                        param: amb_t_c
                        tipText: "해석 대상 부지의 주변 온도를 입력합니다."
                        Layout.preferredWidth: componentFieldW
                    }
                    FloatParamField {
                        param: amb_p_c
                        tipText: "해석 대상 부지의 대기압을 입력합니다."
                        Layout.preferredWidth: componentFieldW
                    }
                    FloatParamField {
                        param: discharge_c
                        tipText: "오리피스의 방출계수를 입력합니다."
                        Layout.preferredWidth: componentFieldW
                    }
                    FloatParamField {
                        param: humidity_c
                        tipText: "해석 대상 부지의 상대습도를 입력합니다."
                        Layout.preferredWidth: componentFieldW
                    }
                    ChoiceParamField {
                        param: nozzle_c
                        tipText: "과팽창 제트의 유효 방출조건을 계산할 가상 노즐 모델을 선택합니다."
                        Layout.preferredWidth: componentFieldW
                    }

                    FormSectionHeader2 {title: "부품"; }
                    Header3Description {
                        txt: ("시스템 내 각 부품 유형의 총수량입니다. 누출빈도와 설비별 누출·폭발 " +
                              "기여율에 반영되며, 동일한 배관·압력 조건의 폭발 과압 자체는 바꾸지 않습니다.")
                        Layout.bottomMargin: 5
                    }

                }

                GridLayout {
                    id: paramLayout2
                    anchors.top: paramLayout1.bottom
                    columns: 2
                    rows: 7
                    columnSpacing: 8
                    flow: GridLayout.TopToBottom

                    IntParamField {
                        param: n_compressors_c
                        tipText: "시스템 내 압축기/펌프 부품 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_vessels_c
                        tipText: "시스템 내 용기 부품 수량 (실린더, 탱크 등)"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_valves_c
                        tipText: "시스템 내 밸브 부품 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_instruments_c
                        tipText: "시스템 내 계측기기 부품 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_joints_c
                        tipText: "시스템 내 조인트 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_hoses_c
                        tipText: "시스템 내 호스 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_filters_c
                        tipText: "시스템 내 필터 부품 수량"
                        Layout.preferredWidth: componentFieldW
                    }

                    IntParamField {
                        param: n_flanges_c
                        tipText: "시스템 내 플랜지 부품 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_exchangers_c
                        tipText: "시스템 내 열교환기 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_vaporizers_c
                        tipText: "시스템 내 기화기 부품 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_arms_c
                        tipText: "시스템 내 로딩 암 수량"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_extra1_c
                        tipText: "유형이 지정되지 않은 추가 부품"
                        Layout.preferredWidth: componentFieldW
                    }
                    IntParamField {
                        param: n_extra2_c
                        tipText: "유형이 지정되지 않은 두 번째 추가 부품 세트"
                        Layout.preferredWidth: componentFieldW
                    }
                }

                ColumnLayout {
                    id: paramLayout3
                    anchors.top: paramLayout2.bottom

                    // ── 공칭충전압력 선택 ───────────────────────────
                    FormSectionHeader3 { title: "공칭충전압력 설정" }
                    Header3Description {
                        txt: ("충전소 등급과 실제 운전압력을 함께 확인하세요. 논문 기준은 " +
                              "700 bar 등급과 87.5 MPa 해석압력입니다.")
                        Layout.bottomMargin: 5
                    }
                    ChoiceParamField {
                        param: h2_pressure_c
                        Layout.preferredWidth: componentFieldW
                    }

                    FormSectionHeader3 { title: "누출 발생 설비 (방호벽 해석의 가정 폭발 중심)" }
                    ChoiceParamField {
                        param: leak_source_c
                        tipText: "선택 설비를 누출점이자 폭발 중심으로 가정합니다. 방호벽 하중과 과압 반경은 이 중심을 사용하며, 방호벽 거리는 이 설비에서 벽까지입니다."
                        Layout.preferredWidth: componentFieldW
                    }

                    // Presentation only: native QRA controls and existing parameter bindings.
                    Rectangle {
                        Layout.preferredWidth: 780
                        Layout.preferredHeight: wallCard.implicitHeight + 16
                        radius: 3
                        color: formBgColor
                        border.color: "#e3e3e3"
                        ColumnLayout {
                            id: wallCard
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                Label { text: "RC 방호벽 구조응답"; font.pointSize: labelFontSize; font.bold: true; Layout.fillWidth: true }
                                BoolParamField {
                                    param: wall_analysis_enabled_c
                                    label.Layout.preferredWidth: 0
                                    input.text: "사용"
                                    Layout.preferredWidth: 75
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                enabled: wall_analysis_enabled_c.value
                                opacity: enabled ? 1 : fadeVal

                                FloatParamField {
                                    param: wall_m2_shape_ratio_c
                                    label.text: "듀발 형상비 r"
                                    showUnitSelector: false
                                    tipText: "입사과압 시간이력의 형상을 정하는 1보다 큰 값입니다."
                                }
                                BoolParamField {
                                    param: wall_duvall_fixed_amplitude_c
                                    label.Layout.preferredWidth: 0
                                    input.text: "입사압 진폭 P₀ 고정 (보조해석)"
                                }
                                Text {
                                    Layout.fillWidth: true
                                    font.pointSize: labelFontSize - 1
                                    wrapMode: Text.WordWrap
                                    text: "입사 임펄스는 BST 계산값을 사용합니다. P₀를 고정하면 형상비 r에 따라 최대 과압이 달라집니다."
                                }
                            }
                            GridLayout {
                                columns: 3
                                columnSpacing: 16
                                rowSpacing: 0
                                enabled: wall_analysis_enabled_c.value
                                opacity: enabled ? 1 : fadeVal
                                FloatParamField {
                                    param: wall_x_c
                                    label.text: "방호벽 거리"
                                    label.Layout.preferredWidth: 110
                                    label.width: 110
                                    label.wrapMode: Text.NoWrap
                                    Layout.preferredWidth: 360
                                    Layout.minimumHeight: 36
                                }
                                Label { text: "철근"; font.pointSize: labelFontSize; Layout.preferredWidth: 80; Layout.alignment: Qt.AlignVCenter }
                                Label { text: "SD400"; font.pointSize: labelFontSize; Layout.alignment: Qt.AlignVCenter }
                                FloatParamField {
                                    param: wall_height_c
                                    label.text: "높이"
                                    label.Layout.preferredWidth: 110
                                    label.width: 110
                                    label.wrapMode: Text.NoWrap
                                    Layout.preferredWidth: 360
                                    Layout.minimumHeight: 36
                                }
                                Label { text: "배근"; font.pointSize: labelFontSize; Layout.preferredWidth: 80; Layout.alignment: Qt.AlignVCenter }
                                Label { text: "D13@300 양면"; font.pointSize: labelFontSize; Layout.alignment: Qt.AlignVCenter }
                                FloatParamField {
                                    param: wall_thickness_c
                                    label.text: "두께"
                                    label.Layout.preferredWidth: 110
                                    label.width: 110
                                    label.wrapMode: Text.NoWrap
                                    Layout.preferredWidth: 360
                                    Layout.minimumHeight: 36
                                }
                                Label { text: "피복"; font.pointSize: labelFontSize; Layout.preferredWidth: 80; Layout.alignment: Qt.AlignVCenter }
                                Label { text: "40 mm"; font.pointSize: labelFontSize; Layout.alignment: Qt.AlignVCenter }
                                FloatParamField {
                                    param: wall_width_c
                                    label.text: "해석폭"
                                    label.Layout.preferredWidth: 110
                                    label.width: 110
                                    label.wrapMode: Text.NoWrap
                                    Layout.preferredWidth: 360
                                    Layout.minimumHeight: 36
                                }
                                Label { text: "지지조건"; font.pointSize: labelFontSize; Layout.preferredWidth: 80; Layout.alignment: Qt.AlignVCenter }
                                Label { text: "하부 고정·상부 자유"; font.pointSize: labelFontSize; Layout.alignment: Qt.AlignVCenter }
                                FloatParamField {
                                    param: wall_length_c
                                    label.text: "방호벽 길이"
                                    label.Layout.preferredWidth: 110
                                    label.width: 110
                                    label.wrapMode: Text.NoWrap
                                    showUnitSelector: true
                                    tipText: "실제 방호벽의 전체 좌우 길이입니다. 기본 단위는 m이며, 해석폭 B와 별도로 배치도에 반영합니다."
                                    Layout.preferredWidth: 360
                                    Layout.minimumHeight: 36
                                }
                                Label { text: "배치도용"; font.pointSize: labelFontSize }
                                Label { text: "미입력: 위치만 표시"; font.pointSize: labelFontSize }
                                FloatParamField {
                                    param: wall_concrete_fc_c
                                    label.text: "콘크리트 강도"
                                    extraText.text: "MPa (사용자 입력)"
                                    label.Layout.preferredWidth: 110
                                    label.width: 110
                                    label.wrapMode: Text.NoWrap
                                    Layout.preferredWidth: 360
                                    Layout.minimumHeight: 36
                                }
                                Label { text: "폭 기준"; font.pointSize: labelFontSize; Layout.preferredWidth: 80; Layout.alignment: Qt.AlignVCenter }
                                Label { text: Number(wall_width_c.value) === 1.0 ? "UNIT_STRIP" : "FULL_WIDTH"; font.pointSize: labelFontSize; Layout.alignment: Qt.AlignVCenter }
                                FloatParamField {
                                    param: wall_damping_percent_c
                                    label.text: "감쇠비"
                                    extraText.text: "%"
                                    label.Layout.preferredWidth: 110
                                    label.width: 110
                                    label.wrapMode: Text.NoWrap
                                    Layout.preferredWidth: 360
                                    Layout.minimumHeight: 36
                                }
                                Item { }
                                Item { }
                            }
                        }
                    }
                    // Other numerical settings remain in configuration.

                    FormSectionHeader3 {title: "연결 배관" }
                    // Header3Description {
                    //     txt: "Size of interconnecting piping"
                    //     Layout.bottomMargin: 5
                    // }

                    FloatParamField {
                        param: pipe_l_c
                        Layout.preferredWidth: componentFieldW
                    }
                    FloatParamField {
                        param: pipe_d_c
                        Layout.preferredWidth: componentFieldW
                    }

                    Item { Layout.preferredHeight: 5 }

                    Rectangle {
                        Layout.preferredHeight: unchokedInputs.height + 10
                        Layout.preferredWidth: unchokedInputs.width + 10
                        radius: 3
                        border.width: 1
                        border.color: "#e3e3e3"
                        color: formBgColor

                        ColumnLayout {
                            id: unchokedInputs
                            anchors.centerIn: parent
                            width: 400
                            anchors.margins: 10

                            Text {
                                text: "방호벽 해석 누출 크기 / 비질식 흐름의 유량 입력"
                                font.italic: true
                                horizontalAlignment: Text.AlignLeft
                                Layout.alignment: Qt.AlignVCenter
                                font.pointSize: labelFontSize
                            }
                            ChoiceParamField {
                                id: massFlowLeakSelector
                                param: mass_flow_leak_c
                                Layout.preferredWidth: componentFieldW
                                enabled: app_form.is_unchoked || wall_analysis_enabled_c.value
                            }
                            FloatParamField {
                                id: massFlowInput
                                param: mass_flow_c
                                Layout.preferredWidth: componentFieldW
                                enabled: app_form.is_unchoked
                            }

                        }
                    }

                    FormSectionHeader3 {title: "충전 수요" }

                    IntParamField {
                        param: n_vehicles_c
                        Layout.preferredWidth: componentFieldW
                        // input.tooltip.text: "Enter a non-negative value"
                    }
                    FloatParamField {
                        param: n_fuelings_c
                        Layout.preferredWidth: componentFieldW
                        showUnitSelector: false
                        // input.tooltip.text: "Enter a non-negative value"
                    }
                    FloatParamField {
                        param: n_vehicle_days_c
                        Layout.preferredWidth: componentFieldW
                        showUnitSelector: false
                        // input.tooltip.text: "Enter a non-negative value"
                    }

                    Item { height: 5}

                    RowLayout
                    {
                        Text {
                            text: "연간 충전 횟수"
                            Layout.preferredWidth: paramLabelWidth
                            font.pointSize: labelFontSize

                            ToolTip {
                                delay: 200
                                timeout: 3000
                                visible: ma.containsMouse
                                text: "연간 총 충전 횟수 = 차량 수 × 1일 충전 횟수 × 운행 일수"
                            }
                            MouseArea {id: ma; anchors.fill: parent; hoverEnabled: true}
                        }

                        Text {
                            id: annualDemandVal
                            text: { (n_vehicles_c.value * n_fuelings_c.value * n_vehicle_days_c.value).toLocaleString(); }
                            font.italic: true
                            font.pointSize: labelFontSize
                            horizontalAlignment: Text.AlignHCenter
                            Layout.preferredWidth: 120
                        }

                    }



                    FormSectionHeader2 {
                        id: subSectionFacility
                        title: "재실자";
                    }
                    LeadText2 {
                        text: ("각 재실자 그룹의 분포, 위치 및 연간 노출 시간을 지정하세요. " +
                         "누출은 (길이, 높이, 너비)에 해당하는 원점에서 발생하며 +x 방향으로 확장됩니다.")
                    }

                    Item {height: 10; }

                    // Occupant groups
                    Rectangle {
                        Layout.preferredWidth: 730
                        color: "#fffbfe"

                        height: occupantContainer.childrenRect.height
                        implicitHeight: occupantContainer.childrenRect.height
                        Behavior on implicitHeight { NumberAnimation { duration: 200 } }


                        Item {
                            // id: occupantSection
                            anchors.fill: parent
                            height: occupantContainer.height
                            anchors.topMargin: 5

                            Column {
                                id: occupantContainer
                                spacing: 10

                                Component.onCompleted: { }
                            }
                        }
                    }

                    IconButton {
                        id: newOccupantBtn
                        Layout.preferredHeight: 50
                        Layout.preferredWidth: 44
                        img: 'plus-solid'
                        tooltip: "재실자 그룹 추가"
                        onClicked: function() {
                            addOccupantGroup();
                        }
                    }
                    Item {height: 10; }

                    FloatParamField {
                        param: exclusion_c
                        tipText: "누출 발생원(예: 장비)이 차지하는 대략적인 공간입니다. 생성된 재실자 위치는 이 구역을 제외합니다."
                    }

                    IntParamField {
                        param: seed_c
                        tipText: "유사 난수 재실자 위치를 결정합니다. 실행 간 이 값을 변경하여 새 위치를 생성하세요."
                    }


                    FormSectionHeader2 {
                        id: subSectionOverrides
                        title: "분석 재정의";
                        Layout.topMargin: 8
                    }
                    LeadText2 {
                        text: ("누출 크기별 연료 방출 및 가스 신뢰도에 대한 선택적 매개변수 재정의입니다. " +
                            "부품별 누출 계산을 대체합니다. 재정의를 비활성화하고 기본 계산 방법을 사용하려면 " +
                             "입력된 값을 지우세요.")
                    }

                    FloatNullableParamField {
                        param: override_d01_c
                        label.Layout.preferredWidth: 210
                        label.wrapMode: Text.WordWrap
                        input.tooltip.text: "음수가 아닌 값을 입력하세요. 이 재정의를 사용하지 않으려면 비워두세요. 연간 누출 빈도가 대신 계산됩니다."
                    }

                    FloatNullableParamField {
                        param: override_d1_c
                        label.Layout.preferredWidth: 210
                        label.wrapMode: Text.WordWrap
                        input.tooltip.text: "음수가 아닌 값을 입력하세요. 이 재정의를 사용하지 않으려면 비워두세요. 연간 누출 빈도가 대신 계산됩니다."
                    }

                    FloatNullableParamField {
                        param: override_1_c
                        label.Layout.preferredWidth: 210
                        label.wrapMode: Text.WordWrap
                        input.tooltip.text: "음수가 아닌 값을 입력하세요. 이 재정의를 사용하지 않으려면 비워두세요. 연간 누출 빈도가 대신 계산됩니다."
                    }

                    FloatNullableParamField {
                        param: override_10_c
                        label.Layout.preferredWidth: 210
                        label.wrapMode: Text.WordWrap
                        input.tooltip.text: "음수가 아닌 값을 입력하세요. 이 재정의를 사용하지 않으려면 비워두세요. 연간 누출 빈도가 대신 계산됩니다."
                    }

                    FloatNullableParamField {
                        param: override_100_c
                        label.Layout.preferredWidth: 210
                        label.wrapMode: Text.WordWrap
                        input.tooltip.text: "음수가 아닌 값을 입력하세요. 이 재정의를 사용하지 않으려면 비워두세요. 연간 누출 빈도가 대신 계산됩니다."
                    }

                    FloatParamField {
                        param: detection_c
                        label.Layout.preferredWidth: 210
                        label.wrapMode: Text.WordWrap
                        tipText: "결과적 사건 발생 전 누출을 감지하고 차단할 확률."
                    }


                    // ==============
                    // DATA / PROBABILITIES
                    FormSectionHeader {
                        id: sectionFreqs
                        title: "빈도 / 확률"
                        iconSrc: 'scroll-solid'
                        Layout.topMargin: 30
                    }

                    FormSectionHeader2 {
                        id: subSectionLeaks
                        title: "부품 연간 누출 빈도";
                        Layout.topMargin: 8
                    }
                    LeadText2 {
                        text: "연간 누출 빈도 분포에 대한 매개변수를 입력하세요"
                        Layout.bottomMargin: 5
                    }

                    Rectangle {
                        height: leakSection.childrenRect.height
                        implicitHeight: leakSection.childrenRect.height
                        Behavior on implicitHeight { NumberAnimation { duration: 100 } }

                        Item {
                            anchors.fill: parent
                            height: leakSection.height
                            anchors.topMargin: 5

                            Column {
                                id: leakSection
                                spacing: 15

                                CollapsibleSection {
                                    id: compressorFreqs
                                    title: "압축기 / 펌프";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: compressorFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: compressor_d01_c}
                                        LognormParamField {param: compressor_d1_c}
                                        LognormParamField {param: compressor_1_c}
                                        LognormParamField {param: compressor_10_c}
                                        LognormParamField {param: compressor_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: vesselFreqs
                                    title: "저장용기";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: vesselFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: vessel_d01_c}
                                        LognormParamField {param: vessel_d1_c}
                                        LognormParamField {param: vessel_1_c}
                                        LognormParamField {param: vessel_10_c}
                                        LognormParamField {param: vessel_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: filterFreqs
                                    title: "필터";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: filterFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: filter_d01_c}
                                        LognormParamField {param: filter_d1_c}
                                        LognormParamField {param: filter_1_c}
                                        LognormParamField {param: filter_10_c}
                                        LognormParamField {param: filter_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: flangeFreqs
                                    title: "플랜지";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: flangeFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: flange_d01_c}
                                        LognormParamField {param: flange_d1_c}
                                        LognormParamField {param: flange_1_c}
                                        LognormParamField {param: flange_10_c}
                                        LognormParamField {param: flange_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: hoseFreqs
                                    title: "호스";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: hoseFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: hose_d01_c}
                                        LognormParamField {param: hose_d1_c}
                                        LognormParamField {param: hose_1_c}
                                        LognormParamField {param: hose_10_c}
                                        LognormParamField {param: hose_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: jointFreqs
                                    title: "조인트";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: jointFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: joint_d01_c}
                                        LognormParamField {param: joint_d1_c}
                                        LognormParamField {param: joint_1_c}
                                        LognormParamField {param: joint_10_c}
                                        LognormParamField {param: joint_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: pipeFreqs
                                    title: "배관";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: pipeFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: pipe_d01_c}
                                        LognormParamField {param: pipe_d1_c}
                                        LognormParamField {param: pipe_1_c}
                                        LognormParamField {param: pipe_10_c}
                                        LognormParamField {param: pipe_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: valveFreqs
                                    title: "밸브";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: valveFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: valve_d01_c}
                                        LognormParamField {param: valve_d1_c}
                                        LognormParamField {param: valve_1_c}
                                        LognormParamField {param: valve_10_c}
                                        LognormParamField {param: valve_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: instrumentFreqs
                                    title: "계측기기";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: instrumentFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: instrument_d01_c}
                                        LognormParamField {param: instrument_d1_c}
                                        LognormParamField {param: instrument_1_c}
                                        LognormParamField {param: instrument_10_c}
                                        LognormParamField {param: instrument_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: exchangerFreqs
                                    title: "열교환기";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: exchangerFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: exchanger_d01_c}
                                        LognormParamField {param: exchanger_d1_c}
                                        LognormParamField {param: exchanger_1_c}
                                        LognormParamField {param: exchanger_10_c}
                                        LognormParamField {param: exchanger_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: vaporizerFreqs
                                    title: "기화기";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: vaporizerFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: vaporizer_d01_c}
                                        LognormParamField {param: vaporizer_d1_c}
                                        LognormParamField {param: vaporizer_1_c}
                                        LognormParamField {param: vaporizer_10_c}
                                        LognormParamField {param: vaporizer_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: armFreqs
                                    title: "로딩 암";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: armFreqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: arm_d01_c}
                                        LognormParamField {param: arm_d1_c}
                                        LognormParamField {param: arm_1_c}
                                        LognormParamField {param: arm_10_c}
                                        LognormParamField {param: arm_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: extra1Freqs
                                    title: "추가 부품 #1";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: extra1Freqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: extra1_d01_c}
                                        LognormParamField {param: extra1_d1_c}
                                        LognormParamField {param: extra1_1_c}
                                        LognormParamField {param: extra1_10_c}
                                        LognormParamField {param: extra1_100_c}
                                    }
                                }

                                CollapsibleSection {
                                    id: extra2Freqs
                                    title: "추가 부품 #2";
                                    w: 800
                                    useBorder: true

                                    ColumnLayout {
                                        parent: extra2Freqs.containerRef
                                        Layout.leftMargin: 28

                                        LeakFreqHeaderRow {}
                                        LognormParamField {param: extra2_d01_c}
                                        LognormParamField {param: extra2_d1_c}
                                        LognormParamField {param: extra2_1_c}
                                        LognormParamField {param: extra2_10_c}
                                        LognormParamField {param: extra2_100_c}
                                    }
                                }

                                Item {height: 150}  // spacer so anim doesn't overlap below content
                            }
                        }
                    }


                    FormSectionHeader2 {
                        id: subSectionFailures
                        title: "디스펜서 고장 확률";
                        Layout.topMargin: 15
                    }
                    LeadText2 {
                        text: "충전 디스펜서의 연간 사고 및 차단 고장 빈도를 설명하는 분포 매개변수를 지정하세요"
                        font.italic: true
                    }

                    FormSectionHeader3 {
                        title: "부품 고장";
                        Layout.topMargin: 8
                    }

                    DistributionParamField {
                        param: fail_nozzle_po_c
                        tipText: ""
                    }
                    DistributionParamField {
                        param: fail_nozzle_ftc_c
                        tipText: ""
                    }
                    DistributionParamField {
                        param: fail_mvalve_ftc_c
                        tipText: ""
                    }
                    DistributionParamField {
                        param: fail_svalve_ftc_c
                        tipText: ""
                    }
                    DistributionParamField {
                        param: fail_svalve_ccf_c
                        tipText: ""
                    }
                    DistributionParamField {
                        param: fail_pvalve_fto_c
                        tipText: ""
                    }
                    DistributionParamField {
                        param: fail_coupling_ftc_c
                        tipText: ""
                    }

                    FormSectionHeader3 {
                        title: "사고";
                        Layout.topMargin: 8
                    }
                    DistributionParamField {
                        param: acc_fuel_overp_c
                        tipText: ""
                    }
                    DistributionParamField {
                        param: acc_driveoff_c
                        tipText: ""
                    }


                    // ======================
                    // IGNITION PROBABILITIES
                    FormSectionHeader2 {
                        id: subSectionIgnitions
                        title: "점화 확률";
                        Layout.topMargin: 15
                    }
                    LeadText2 {
                        text: "유량 임계값을 추가/제거하고 해당 점화 확률을 수정하세요"
                        font.italic: true
                    }

                    // Item {
                    //     Layout.preferredHeight: 5
                    //     Layout.preferredWidth: 20
                    // }
                    RowLayout {
                        Text {
                            text: "점화 유량 임계값 추가"
                            horizontalAlignment: Text.AlignLeft
                            Layout.alignment: Qt.AlignVCenter | Qt.AlignHCenter
                            font.pointSize: labelFontSize
                            Layout.preferredWidth: 198
                            wrapMode: Text.WordWrap
                        }
                        FloatNullInput {
                            id: newIgnitionInput
                            w: 100
                            min: 0
                            isNull: true
                            tooltip.text: "양수를 입력하여 새 임계값을 추가하세요"
                        }
                        Text {
                            text: "kg/s"
                            horizontalAlignment: Text.AlignLeft
                            Layout.alignment: Qt.AlignVCenter | Qt.AlignHCenter
                            font.pointSize: labelFontSize
                            Layout.preferredWidth: 40
                            wrapMode: Text.WordWrap
                        }
                        IconButton {
                            id: newIgnitionBtn
                            Layout.preferredHeight: 40
                            Layout.preferredWidth: 40
                            img: 'plus-solid'
                            tooltip: "점화 유량 임계값 추가"
                            onClicked: function() {
                                newIgnitionBtn.forceActiveFocus();
                                addIgnition();
                            }
                        }

                    }

                    Rectangle {
                        Layout.preferredWidth: 730
                        color: "#fffbfe"

                        height: ignitionContainer.childrenRect.height
                        implicitHeight: ignitionContainer.childrenRect.height
                        Behavior on implicitHeight { NumberAnimation { duration: 200 } }


                        Item {
                            anchors.fill: parent
                            height: ignitionContainer.height
                            anchors.topMargin: 5

                            Column {
                                id: ignitionContainer
                                spacing: 10

                                Component.onCompleted: { }
                            }
                        }
                    }


                    // ==================
                    // CONSEQUENCE MODELS
                    FormSectionHeader {
                        id: sectionConseqModels
                        title: "결과 모델"
                        iconSrc: 'fire-solid'
                        Layout.topMargin: 35
                    }

                    FormSectionHeader3 {title: "물리적 결과 모델 옵션"; Layout.topMargin: 8; }
                    Header3Description {
                        txt: ("BST/TNT 선택과 해당 계수는 폭발 과압·임펄스 및 방호벽 구조응답에 " +
                              "전달됩니다. Mach 값은 BST를 선택한 경우에만 사용됩니다.")
                        Layout.bottomMargin: 5
                    }

                    ChoiceParamField {
                        param: overp_method_c;
                        tipText: "비구속 과압 계산 모델"
                    }

                    ChoiceParamField {
                        param: mach_speed_c;
                        enabled: overp_method_c.value === "bst"
                        opacity: overp_method_c.value === "bst" ? 1 : 0.3
                        tipText: "BST 과압 방법에 대한 화염 전면 속도"
                    }

                    FloatParamField {
                        param: tnt_factor_c;
                        enabled: overp_method_c.value === "tnt"
                        opacity: overp_method_c.value === "tnt" ? 1 : 0.3
                        input.Layout.preferredWidth: defaultSelectorW;
                        input.Layout.maximumWidth: defaultSelectorW;
                    }

                    FormSectionHeader3 {title: "피해 모델 옵션"; Layout.topMargin: 8; }

                    ChoiceParamField {
                        param: thermal_probit_c;
                        tipText: "제트 화재의 열유속으로 인한 개인 사망 확률을 계산하는 모델"
                    }

                    FloatParamField {
                        param: exposure_time_c;
                        input.Layout.preferredWidth: defaultSelectorW;
                        input.Layout.maximumWidth: defaultSelectorW;
                        tipText: "개인이 제트 화재 열유속에 노출되는 시간"
                    }

                    ChoiceParamField {
                        param: overp_probit_c;
                        label.wrapMode: Text.WordWrap;
                        tipText: "폭발로 인한 과압에 의한 개인 사망 확률을 계산하는 모델"
                    }

                    // Rectangle {
                    //     visible: overp_method_c.value === 'bauwens' && (overp_probit_c.value === 'head' || overp_probit_c.value === 'coll')
                    //     Layout.preferredWidth: 550
                    //     Layout.preferredHeight: 48
                    //     radius: 5
                    //     color: color_danger
                    //
                    //     Text {
                    //         id: bauwensAlertText
                    //         anchors.margins: 5
                    //         anchors.fill: parent
                    //         horizontalAlignment: Text.AlignLeft
                    //         text: ("Overpressure method 'Bauwens' does not produce impulse values and cannot be used with " +
                    //             "overpressure probit models 'TNO - Head Impact' or 'TNO - Structural Collapse'")
                    //         font.pointSize: labelFontSize
                    //         font.bold: true
                    //         color: color_text_danger
                    //         wrapMode: Text.WordWrap
                    //     }
                    // }

                }
            }
        }

        // =========================
        // ==== Analysis Button ====  (FlickableForm 밖 - 항상 보임)
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Material.color(Material.Blue, Material.Shade400)
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 52
            Layout.leftMargin: 15
            Layout.bottomMargin: 4

            Rectangle {
                id: submitBtn
                width: 120
                height: 44
                radius: 6
                color: submitBtnMouse.pressed ? "#1148a8" : (submitBtnMouse.containsMouse ? "#1a5cd8" : "#1565C0")
                Layout.alignment: Qt.AlignVCenter

                Behavior on color { ColorAnimation { duration: 80 } }

                Row {
                    anchors.centerIn: parent
                    spacing: 6

                    AppIcon {
                        anchors.verticalCenter: parent.verticalCenter
                        icon.width: 20
                        source: 'bolt-solid'
                        iconColor: "white"
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "분석"
                        font.pixelSize: 18
                        font.bold: true
                        color: "white"
                    }
                }

                MouseArea {
                    id: submitBtnMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        parent.forceActiveFocus();
                        app_form.request_analysis("qra");
                    }
                }
            }

            Rectangle {
                id: alert
                color: alertStatus === 0 ? color_danger : color_warning;
                radius: 5
                Layout.alignment: Qt.AlignVCenter
                Layout.leftMargin: 10
                Layout.preferredWidth: alertIcon.width + 20 + alertText.contentWidth
                Layout.preferredHeight: hasAlert ? 24 * alertText.lineCount : 0
                Behavior on Layout.preferredHeight { NumberAnimation { duration: 100 }}
                Behavior on Layout.preferredWidth { NumberAnimation { duration: 100 }}

                RowLayout {
                    id: alertContents
                    spacing: 5
                    anchors.verticalCenter: parent.verticalCenter

                    AppIcon {
                        id: alertIcon
                        source: 'circle-exclamation-solid'
                        iconColor: alertStatus === 0 ? color_text_danger : color_text_warning;
                        Layout.alignment: Qt.AlignVCenter
                        visible: hasAlert
                    }
                    Text {
                        id: alertText
                        text: alertMsg
                        Layout.maximumWidth: 650
                        Layout.maximumHeight: 50
                        Layout.alignment: Qt.AlignVCenter
                        color: alertStatus === 0 ? color_text_danger : color_text_warning;
                        maximumLineCount: 2
                        font.pointSize: labelFontSize
                        font.bold: true
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }

    }
}
